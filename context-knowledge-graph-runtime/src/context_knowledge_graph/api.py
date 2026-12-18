import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from .config import ROOT, Settings
from .explorer import router as explorer_router
from .repository import Repository


def create_app(settings=None, repository=None):
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app):
        if not settings.demo_mode:
            raise RuntimeError(
                "This release serves synthetic demo data only; configure real identity before disabling demo mode"
            )
        app.state.repo = repository or Repository(settings)
        app.state.capacity = asyncio.Semaphore(settings.max_runs)
        try:
            yield
        finally:
            app.state.repo.close()

    app = FastAPI(title="Context Knowledge Graph Studio", lifespan=lifespan)
    app.include_router(explorer_router)

    @app.get("/api/health")
    async def health():
        return {"status": "ok", "demo_only": True}

    web = ROOT / "web" / "dist"
    if web.exists():
        app.mount("/", StaticFiles(directory=web, html=True), name="web")
    return app


app = create_app()
