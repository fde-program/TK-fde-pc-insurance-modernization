from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.config import STATIC_DIR, TEMPLATES_DIR, Settings
from app.db import initialize
from app.display import plain_date, plain_time
from app.domain import ALLOWED_TRANSITIONS
from app.legacy.coverage import coverage_view
from app.legacy.fnol_v1 import FnolBridgeService
from app.modernization.claim_assistant import ClaimAssistant
from app.modernization.local_baseline import (
    TOOL_SPECS,
    DeterministicSummaryGateway,
    KeywordEvidenceRetriever,
)
from app.modernization.model_log import configure_model_log
from app.modernization.policy_search import policy_search_from_settings
from app.modernization.request_agent import RequestAgent
from app.repositories import Repositories
from app.routes import api, api_v1, web
from app.routes.context import page_context
from app.seed import seed_database
from app.services.assistant_runs import AssistantRunService
from app.services.claims import ClaimService
from app.services.evidence import EvidenceService
from app.services.requests import RequestService

SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'; "
        "connect-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'"
    ),
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
}


def create_app(settings: Settings | None = None) -> FastAPI:
    active_settings = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if active_settings.seed_on_start:
            seed_database(active_settings.database_path)
        else:
            # Adds tables that are new since the file was made; never touches existing rows.
            initialize(active_settings.database_path)
        yield

    app = FastAPI(
        title="Juniper Vale Mutual Loss Desk",
        description="Policy, claim, and evidence operations for Juniper Vale Mutual.",
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/api/docs",
        redoc_url=None,
    )
    repositories = Repositories(active_settings.database_path)
    templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
    templates.env.filters["money"] = lambda value: f"${value:,.0f}"
    templates.env.filters["coverage"] = coverage_view
    templates.env.filters["plain_date"] = plain_date
    templates.env.filters["plain_time"] = plain_time
    app.state.settings = active_settings
    app.state.repositories = repositories
    app.state.templates = templates
    app.state.claim_service = ClaimService(repositories)
    app.state.evidence_service = EvidenceService(repositories)
    app.state.fnol_bridge = FnolBridgeService(repositories, app.state.claim_service)
    app.state.model_gateway = DeterministicSummaryGateway()
    app.state.retriever = KeywordEvidenceRetriever(repositories)
    app.state.policy_search = policy_search_from_settings(
        active_settings.policy_meaning, active_settings.policy_rerank
    )
    configure_model_log(active_settings.model_log)
    app.state.claim_assistant = ClaimAssistant(
        repositories,
        mode=active_settings.assistant_mode,
        model=active_settings.assistant_model,
        gateway_model=active_settings.gateway_model,
        timeout_seconds=active_settings.model_timeout_seconds,
        max_tokens=active_settings.model_max_tokens,
        policy_search=app.state.policy_search,
    )
    app.state.request_agent = RequestAgent(
        repositories,
        app.state.policy_search,
        mode=active_settings.assistant_mode,
        model=active_settings.gateway_model,
        timeout_seconds=active_settings.model_timeout_seconds,
        ledger=app.state.claim_assistant.ledger,
    )
    app.state.assistant_runs = AssistantRunService(repositories)
    app.state.request_service = RequestService(repositories, secret=active_settings.session_secret)
    app.state.tool_specs = TOOL_SPECS
    app.state.allowed_transitions = ALLOWED_TRANSITIONS

    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    app.include_router(web.router)
    app.include_router(api.router)
    app.include_router(api_v1.router)

    @app.middleware("http")
    async def secure_local_response(request: Request, call_next):
        response = await call_next(request)
        for header, value in SECURITY_HEADERS.items():
            response.headers[header] = value
        return response

    @app.exception_handler(HTTPException)
    async def http_exception_handler(request: Request, exc: HTTPException):
        if request.url.path.startswith("/api/"):
            return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
        return templates.TemplateResponse(
            request,
            "error.html",
            page_context(
                request,
                title=f"{exc.status_code} request stopped",
                status_code=exc.status_code,
                detail=str(exc.detail),
            ),
            status_code=exc.status_code,
        )

    return app


app = create_app()
