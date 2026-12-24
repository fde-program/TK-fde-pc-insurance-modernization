from __future__ import annotations

import json
from datetime import date
from urllib.parse import quote

from fastapi import APIRouter, Form, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse

from app.auth import (
    COOKIE_NAME,
    current_actor,
    require_actor,
    require_permission,
    verify_csrf,
)
from app.domain import ClaimStatus, DomainError, EvidenceStatus, Permission
from app.legacy.coverage import UnknownCoverageShape, coverage_view
from app.modernization.claim_context import redactor_for
from app.modernization.claim_tools import LOOKUPS
from app.modernization.missing_items import claim_origin, find_missing
from app.modernization.policy_search import PolicySearchResult
from app.modernization.request_agent import REASONS
from app.modernization.request_draft import with_draft
from app.modernization.request_memory import already_asked
from app.routes.context import page_context

router = APIRouter()


def templates(request: Request):
    return request.app.state.templates


def redirect(path: str, *, notice: str = "", error: str = "") -> RedirectResponse:
    if notice:
        path = path + "?notice=" + quote(notice)
    if error:
        path = path + "?error=" + quote(error)
    return RedirectResponse(path, status_code=status.HTTP_303_SEE_OTHER)


def claim_page(claim_number: str) -> str:
    """This claim's page. The number can come from the address bar, so it is always escaped."""

    return "/claims/" + quote(claim_number, safe="")


@router.get("/welcome", response_class=HTMLResponse)
def welcome(request: Request):
    if current_actor(request):
        return redirect("/")
    return templates(request).TemplateResponse(
        request, "welcome.html", page_context(request, title="Choose a role")
    )


@router.post("/session")
def set_session(request: Request, actor_id: str = Form(...)):
    actor = request.app.state.repositories.get_actor(actor_id)
    if actor is None:
        raise HTTPException(status_code=400, detail="Unknown local role.")
    response = redirect("/", notice=f"Working as {actor.name}.")
    response.set_cookie(
        COOKIE_NAME,
        actor.id,
        httponly=True,
        samesite="lax",
        secure=False,
        max_age=60 * 60 * 8,
    )
    return response


@router.post("/session/clear")
def clear_session(request: Request, csrf: str = Form(...)):
    actor = require_actor(request)
    verify_csrf(request.app.state.settings.session_secret, actor.id, csrf)
    response = redirect("/welcome")
    response.delete_cookie(COOKIE_NAME)
    return response


@router.get("/", response_class=HTMLResponse)
def dashboard(request: Request):
    actor = current_actor(request)
    if actor is None:
        return redirect("/welcome")
    data = request.app.state.repositories.dashboard()
    return templates(request).TemplateResponse(
        request,
        "dashboard.html",
        page_context(request, title="Open work", dashboard=data),
    )


@router.get("/policies", response_class=HTMLResponse)
def policies(request: Request, q: str = ""):
    require_permission(request, Permission.VIEW_POLICY)
    rows = request.app.state.repositories.list_policies(q)
    return templates(request).TemplateResponse(
        request,
        "policies.html",
        page_context(request, title="Policy register", policies=rows, query=q),
    )


@router.get("/policies/{policy_number}", response_class=HTMLResponse)
def policy_detail(request: Request, policy_number: str):
    require_permission(request, Permission.VIEW_POLICY)
    policy = request.app.state.repositories.get_policy(policy_number)
    if policy is None:
        raise HTTPException(status_code=404, detail="Policy not found.")
    return templates(request).TemplateResponse(
        request,
        "policy_detail.html",
        page_context(request, title=policy_number, policy=policy),
    )


@router.get("/claims", response_class=HTMLResponse)
def claims(request: Request, q: str = "", status_filter: str = ""):
    require_permission(request, Permission.VIEW_CLAIM)
    rows = request.app.state.repositories.list_claims(q, status_filter)
    return templates(request).TemplateResponse(
        request,
        "claims.html",
        page_context(
            request,
            title="Claim register",
            claims=rows,
            query=q,
            status_filter=status_filter,
            claim_statuses=[item.value for item in ClaimStatus],
        ),
    )


@router.get("/claims/new", response_class=HTMLResponse)
def new_claim(request: Request, policy_number: str = ""):
    require_permission(request, Permission.CREATE_CLAIM)
    policy = request.app.state.repositories.get_policy(policy_number) if policy_number else None
    return templates(request).TemplateResponse(
        request,
        "claim_new.html",
        page_context(
            request,
            title="Record first notice",
            selected_policy=policy,
            policies=request.app.state.repositories.list_policies(),
        ),
    )


@router.post("/claims")
def create_claim(
    request: Request,
    policy_number: str = Form(...),
    incident_date: str = Form(...),
    loss_type: str = Form(...),
    summary: str = Form(...),
    location: str = Form(...),
    csrf: str = Form(...),
):
    actor = require_permission(request, Permission.CREATE_CLAIM)
    verify_csrf(request.app.state.settings.session_secret, actor.id, csrf)
    try:
        claim_number = request.app.state.claim_service.create_claim(
            actor=actor,
            policy_number=policy_number,
            incident_date=incident_date,
            loss_type=loss_type,
            summary=summary,
            location=location,
        )
    except DomainError as exc:
        return redirect("/claims/new", error=str(exc))
    return redirect(claim_page(claim_number), notice="First notice recorded.")


@router.get("/claims/{claim_number}", response_class=HTMLResponse)
def claim_detail(request: Request, claim_number: str):
    require_permission(request, Permission.VIEW_CLAIM)
    return _render_claim(request, claim_number)


@router.post("/claims/{claim_number}/ask", response_class=HTMLResponse)
def ask_about_claim(
    request: Request,
    claim_number: str,
    question: str = Form(...),
    csrf: str = Form(...),
):
    """Read-only: answers a question about the claim and changes nothing.

    The question and answer are rendered once and never stored or logged.
    """

    actor = require_permission(request, Permission.VIEW_CLAIM)
    verify_csrf(request.app.state.settings.session_secret, actor.id, csrf)
    assistant = request.app.state.claim_assistant
    if not assistant.enabled:
        raise HTTPException(status_code=404, detail="The claim assistant is turned off.")
    question = question.strip()
    if not question:
        return _render_claim(request, claim_number, assistant_error="Type a question first.")
    answer = assistant.ask(claim_number, question, actor_id=actor.id)
    if answer is None:
        raise HTTPException(status_code=404, detail="Claim not found.")
    return _render_claim(request, claim_number, assistant_answer=answer)


@router.post("/claims/{claim_number}/policy-search", response_class=HTMLResponse)
def search_claim_policy(
    request: Request,
    claim_number: str,
    query: str = Form(...),
    csrf: str = Form(...),
):
    """Read-only: searches this claim's own policy wording and changes nothing.

    The search text is redacted first, rendered once, and never stored or logged.
    """

    actor = require_permission(request, Permission.VIEW_CLAIM)
    verify_csrf(request.app.state.settings.session_secret, actor.id, csrf)
    claim = request.app.state.repositories.get_claim(claim_number)
    if claim is None:
        raise HTTPException(status_code=404, detail="Claim not found.")
    if not query.strip():
        return _render_claim(
            request, claim_number, policy_search_error="Type what you are looking for first."
        )
    return _render_claim(request, claim_number, policy_result=_search_policy(request, claim, query))


@router.post("/claims/{claim_number}/next-step", response_class=HTMLResponse)
def prepare_next_step(request: Request, claim_number: str, csrf: str = Form(...)):
    """Look this claim up and show a draft note. Changes nothing on the claim.

    The run is saved, without content. The draft is shown once and never stored or logged.
    """

    actor = require_permission(request, Permission.PREPARE_REQUEST)
    verify_csrf(request.app.state.settings.session_secret, actor.id, csrf)
    claim = request.app.state.repositories.get_claim(claim_number)
    if claim is None:
        raise HTTPException(status_code=404, detail="Claim not found.")
    needs_note = find_missing(claim).next_item is not None
    repositories = request.app.state.repositories
    draft_id = ""

    def work(number: str):
        nonlocal draft_id
        result = request.app.state.request_agent.run(
            claim_number, actor_id=actor.id, needs_note=needs_note, run_id=number
        )
        # Read again: someone may have changed the claim while the assistant was reading.
        latest = repositories.get_claim(claim_number)
        requests = repositories.list_claim_requests(claim_number)
        draft_id = request.app.state.request_service.draft_token(
            actor=actor, run_number=number, claim=latest, requests=requests
        )
        return with_draft(result, latest, requests)

    run_number, result = request.app.state.assistant_runs.record(
        actor=actor, claim_number=claim_number, work=work
    )
    return _render_claim(
        request, claim_number, run_number=run_number, run_result=result, draft_id=draft_id
    )


@router.post("/claims/{claim_number}/requests")
def approve_request(
    request: Request,
    claim_number: str,
    csrf: str = Form(...),
    run_number: str = Form(...),
    draft_id: str = Form(...),
    recipient: str = Form(""),
    text: str = Form(""),
):
    """The adjuster approves a note. It is saved, never sent, and the status doesn't change."""

    actor = require_permission(request, Permission.APPROVE_REQUEST)
    verify_csrf(request.app.state.settings.session_secret, actor.id, csrf)
    try:
        saved = request.app.state.request_service.approve(
            actor=actor,
            claim_number=claim_number,
            run_number=run_number,
            draft_id=draft_id,
            recipient=recipient,
            text=text,
        )
    except DomainError as exc:
        return redirect(claim_page(claim_number), error=str(exc))
    notice = "Approved. Not sent: copy it into your usual channel."
    if not saved:
        notice = "This draft was already approved, so it was saved once. Not sent."
    return redirect(claim_page(claim_number), notice=notice)


def _loss_date(claim) -> date | None:
    try:
        return date.fromisoformat(claim["incident_date"])
    except (TypeError, ValueError):
        return None


def _search_policy(request: Request, claim, query: str | None = None) -> PolicySearchResult:
    search = request.app.state.policy_search
    loss_date = _loss_date(claim)
    if loss_date is None:
        return PolicySearchResult(status="no_document")
    if query is None:
        return search.context(claim["policy_number"], loss_date)
    return search.search(claim["policy_number"], loss_date, query, redact=redactor_for(claim))


def _render_claim(request: Request, claim_number: str, **extra):
    claim = request.app.state.repositories.get_claim(claim_number)
    if claim is None:
        raise HTTPException(status_code=404, detail="Claim not found.")
    requests = request.app.state.repositories.list_claim_requests(claim_number)
    policy_result = extra.get("policy_result") or _search_policy(request, claim)
    current = ClaimStatus(claim["status"])
    transitions = [item.value for item in request.app.state.allowed_transitions[current]]
    try:
        snapshot_view = coverage_view(claim["coverage_snapshot"])
    except UnknownCoverageShape:
        snapshot_view = None  # The page says the amounts are unknown.
    mirror_diverged = (
        claim["policy_status"] != "ACTIVE"
        or json.loads(claim["policy_coverage_json"]) != claim["coverage_snapshot"]
    )
    return templates(request).TemplateResponse(
        request,
        "claim_detail.html",
        page_context(
            request,
            title=claim_number,
            claim=claim,
            snapshot_view=snapshot_view,
            missing=find_missing(claim),
            origin=claim_origin(claim),
            run_result=extra.get("run_result"),
            run_number=extra.get("run_number", ""),
            draft_id=extra.get("draft_id", ""),
            asked_for=already_asked(claim, requests),
            assistant_runs=request.app.state.repositories.list_assistant_runs(claim_number),
            lookups=LOOKUPS,
            run_reasons=REASONS,
            mirror_diverged=mirror_diverged,
            transitions=transitions,
            evidence_statuses=[EvidenceStatus.VERIFIED.value, EvidenceStatus.REJECTED.value],
            assistant_enabled=request.app.state.claim_assistant.enabled,
            assistant_answer=extra.get("assistant_answer"),
            assistant_error=extra.get("assistant_error", ""),
            policy=policy_result,
            policy_search_error=extra.get("policy_search_error", ""),
        ),
    )


@router.post("/claims/{claim_number}/evidence")
def add_evidence(
    request: Request,
    claim_number: str,
    title: str = Form(...),
    category: str = Form(...),
    source: str = Form(...),
    body: str = Form(...),
    csrf: str = Form(...),
):
    actor = require_permission(request, Permission.ADD_EVIDENCE)
    verify_csrf(request.app.state.settings.session_secret, actor.id, csrf)
    try:
        request.app.state.evidence_service.add(
            actor=actor,
            claim_number=claim_number,
            title=title,
            category=category,
            source=source,
            body=body,
        )
    except DomainError as exc:
        return redirect(claim_page(claim_number), error=str(exc))
    return redirect(claim_page(claim_number), notice="Evidence record added.")


@router.post("/evidence/{evidence_number}/review")
def review_evidence(
    request: Request,
    evidence_number: str,
    review_status: str = Form(...),
    note: str = Form(...),
    csrf: str = Form(...),
):
    actor = require_permission(request, Permission.VERIFY_EVIDENCE)
    verify_csrf(request.app.state.settings.session_secret, actor.id, csrf)
    try:
        claim_number = request.app.state.evidence_service.review(
            actor=actor,
            evidence_number=evidence_number,
            status=EvidenceStatus(review_status),
            note=note,
        )
    except (DomainError, ValueError) as exc:
        evidence = request.app.state.repositories.get_evidence(evidence_number)
        target = claim_page(evidence["claim_number"]) if evidence else "/claims"
        return redirect(target, error=str(exc))
    return redirect(claim_page(claim_number), notice="Evidence review recorded.")


@router.post("/claims/{claim_number}/transition")
def transition_claim(
    request: Request,
    claim_number: str,
    target: str = Form(...),
    note: str = Form(...),
    csrf: str = Form(...),
):
    actor = require_permission(request, Permission.TRANSITION_CLAIM)
    verify_csrf(request.app.state.settings.session_secret, actor.id, csrf)
    try:
        request.app.state.claim_service.transition(
            actor=actor,
            claim_number=claim_number,
            target=ClaimStatus(target),
            note=note,
        )
    except (DomainError, ValueError) as exc:
        return redirect(claim_page(claim_number), error=str(exc))
    return redirect(claim_page(claim_number), notice="Claim state updated.")


@router.post("/claims/{claim_number}/decision")
def decide_claim(
    request: Request,
    claim_number: str,
    decision: str = Form(...),
    reason: str = Form(...),
    csrf: str = Form(...),
    approved_amount: str = Form(""),
):
    actor = require_permission(request, Permission.DECIDE_CLAIM)
    verify_csrf(request.app.state.settings.session_secret, actor.id, csrf)
    try:
        request.app.state.claim_service.decide(
            actor=actor,
            claim_number=claim_number,
            decision=ClaimStatus(decision),
            reason=reason,
            approved_amount=approved_amount,
        )
    except (DomainError, ValueError) as exc:
        return redirect(claim_page(claim_number), error=str(exc))
    return redirect(claim_page(claim_number), notice="Human decision recorded.")


@router.get("/system", response_class=HTMLResponse)
def system_evidence(request: Request):
    require_permission(request, Permission.VIEW_SYSTEM)
    return templates(request).TemplateResponse(
        request,
        "system.html",
        page_context(
            request,
            title="System evidence",
            audit=request.app.state.repositories.list_audit(),
            tool_specs=request.app.state.tool_specs,
            operations=request.app.state.repositories.operations(),
        ),
    )
