import uvicorn

from app.config import Settings

if __name__ == "__main__":
    # Reads .env (if present) so host, port and the assistant settings come from one place.
    settings = Settings.from_env()
    uvicorn.run("app.main:app", host=settings.host, port=settings.port, reload=False)
