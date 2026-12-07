"""The deployment entry point: one FastAPI application with feature-owned routers."""

from contextlib import asynccontextmanager, nullcontext
from pathlib import Path

import psycopg
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.exceptions import HTTPException

from .features.dashboard.domain.engine import ValidationError as WatchValidation
from .features.dashboard.domain.server import running_scheduler
from .features.dashboard.domain.store import ConfigurationConflict
from .features.valuation.domain.workspace import Conflict
from .features.hub.domain.library import ItemNotFound
from .features.portfolio.controller import create_router as portfolio_router
from .features.portfolio.repository import PortfolioRepository
from .features.trading.domain.model import ConflictError
from .features.dashboard import controller as dashboard
from .features.hub import controller as hub
from .features.trading import controller as trading
from .features.valuation import controller as valuation
from .features.valuation import evidence_controller as evidence
from .features.dashboard.repository import DashboardStore
from .features.hub.repository import PostgresLibrary
from .features.trading.repository import TradingStore
from .features.valuation.repository import PostgresWorkspace
from .features.valuation.paths import RESOURCE_ROOT
from .features.valuation.evidence import ResearchContext
from .http_policy import BrowserPolicy
from .migrate import migrate
from .jobs.repository import JobConflict, JobRepository
from .jobs.settings import router as agent_settings_router
from .jobs.controller import router as worker_router
from .features.valuation.execution import StageExecution
from .settings import Settings


class ErrorResponse(BaseModel):
    error: str
    fields: list[list[str | int]] | None = None
    checks: list[dict] | None = None


# Docker/Uvicorn calls this factory once per process. It checks packaged assets, applies schema migrations and connects feature repositories before serving requests.
def create_app(settings: Settings | None = None, *, thread_id=None):
    # Use an explicitly supplied test/configuration object or validate the real deployment environment.
    settings = settings or Settings.from_env()
    # Locate the built frontend entry document; source TypeScript alone is insufficient for serving the app.
    index = settings.frontend / "index.html"
    # Fail startup clearly when the image or native checkout lacks its compiled browser client.
    if not index.is_file():
        # Explain the missing build prerequisite rather than returning broken pages later.
        raise RuntimeError("Build the React frontend first (app/frontend/package.json).")
    # Check a required packaged financial-workflow contract before accepting requests.
    if not (RESOURCE_ROOT / "orchestrator/service.json").is_file():
        # Reject an incomplete release that omitted the backend workflow resources.
        raise RuntimeError("The Valuation backend is missing its workflow contracts.")
    # Create the configured writable valuation storage path, normally supplied by a persistent volume.
    settings.valuation_root.mkdir(parents=True, exist_ok=True)
    # Apply append-only SQL migrations transactionally; invalid or changed history stops startup.
    migrate(settings.dsn)
    # Connect the dashboard repository to the selected PostgreSQL database.
    board = DashboardStore(settings.dsn)
    # Connect Hub records to PostgreSQL and original attachment bytes to their persistent file tree.
    library = PostgresLibrary(settings.dsn, settings.hub_root)
    # Connect valuation state and evidence, optionally recording the explicitly selected conversation.
    workspace = PostgresWorkspace(settings.dsn, settings.valuation_root, thread_id=thread_id)
    # Select the original financial-evidence subtree within the configured persistent storage.
    financial_files = workspace.root / "StockValution"
    # Ensure the evidence directory exists without replacing any existing files.
    financial_files.mkdir(exist_ok=True)

    # Define startup/shutdown behavior for the ASGI server lifespan.
    @asynccontextmanager
    # Hold the background source scheduler for exactly the application server lifetime.
    async def lifespan(app):
        # Start monitoring only when WORKSPACE_SCHEDULER enables it; maintenance/recovery can disable it.
        with running_scheduler(board) if settings.scheduler else nullcontext():
            # Keep the selected context active while serving, then clean it up at application shutdown.
            yield

    # Register APIs, request policy, health endpoints and worker callbacks with the prepared repositories.
    app = api_application(settings, board, library, workspace, lifespan=lifespan)
    # Expose the compiled browser entry and assets at the existing feature URLs.
    add_browser_pages(app, settings.frontend)
    # Return the configured ASGI object to the server; the server owns its request loop.
    return app


# Create the HTTP surface separately from startup side effects, allowing isolated API tests to supply their own repositories.
def api_application(settings, board, library, workspace, *, lifespan=None):
    """Register the deployed API without starting services, migrating data or mounting assets."""
    # Locate the built frontend entry document; source TypeScript alone is insufficient for serving the app.
    index = settings.frontend / "index.html"
    # Select the original financial-evidence subtree within the configured persistent storage.
    financial_files = workspace.root / "StockValution"
    app = FastAPI(title="Cohilo", version="1.0.0", lifespan=lifespan,
                  docs_url=None, redoc_url=None, responses={
                      422: {"model": ErrorResponse, "description": "Invalid request or source checks failed."},
                  })
    app.add_middleware(BrowserPolicy, settings=settings)
    app.include_router(dashboard.router(board))
    app.include_router(hub.router(library))
    jobs = JobRepository(settings.dsn, lease_seconds=settings.job_lease_seconds,
                         run_timeout_seconds=settings.job_timeout_seconds,
                         queue_timeout_seconds=settings.job_queue_timeout_seconds)
    execution = StageExecution(workspace, jobs, enabled=bool(settings.runner_token))
    app.include_router(valuation.router(workspace, execution=execution))
    app.include_router(worker_router(execution, settings.runner_token))
    app.include_router(agent_settings_router(jobs))
    app.include_router(evidence.router(ResearchContext(workspace, library)))
    app.include_router(portfolio_router(PortfolioRepository(settings.dsn)))
    app.include_router(trading.router(TradingStore(settings.dsn)))
    add_error_handlers(app)

    @app.get("/health/live", tags=["Operations"])
    # Liveness confirms this process answers and identifies its configured workspace; it does not prove the database is available.
    def live() -> dict:
        return {"status": "live", "instance": settings.identity}

    @app.get("/health/ready", tags=["Operations"])
    # Readiness additionally checks a short database query and the required persistent/build paths; failures return HTTP 503.
    def ready():
        try:
            with psycopg.connect(settings.dsn, connect_timeout=3) as db:
                db.execute("SELECT 1 FROM workspace_migrations LIMIT 1")
            if index.is_file() and settings.hub_root.is_dir() and financial_files.is_dir():
                return {"status": "ready"}
        except psycopg.Error:
            pass
        return JSONResponse({"status": "unavailable"}, status_code=503)

    @app.get("/api/status", tags=["Operations"])
    @app.head("/api/status", include_in_schema=False)
    # Expose authenticated application/storage identity for operator and update verification.
    def status() -> dict:
        return {"application": "Cohilo", "backend": "FastAPI",
                "storage": "PostgreSQL", "workspace": workspace.identifier}

    # Authentication is enforced by BrowserPolicy before FastAPI dispatches a route.
    schema = app.openapi()
    schema["components"].setdefault("securitySchemes", {}).update({"workspaceBasic": {
        "type": "http", "scheme": "basic",
        "description": "Required for remote workspaces and when a loopback workspace password is configured.",
    }})
    schema["security"] = [{"workspaceBasic": []}, {}]
    for path in ("/health/live", "/health/ready"):
        schema["paths"][path]["get"]["security"] = []
    # Return the configured ASGI object to the server; the server owns its request loop.
    return app


# Mount the packaged single frontend at the supported browser routes, using the directory chosen in Settings.
def add_browser_pages(app, frontend: Path):
    index = frontend / "index.html"
    tabs = ("/dashboard", "/hub", "/valuation", "/portfolio", "/trading")
    configurations = "/dashboard/configurations"
    redirects = {tab: tab + "/" for tab in tabs}
    redirects.update({"/": "/dashboard/", configurations + "/": configurations})

    def canonical_page(request: Request):
        # Keep the browser's public scheme and authority when TLS terminates at a proxy.
        target = redirects[request.scope["path"]]
        query = request.scope["query_string"].decode("latin-1")
        return RedirectResponse(target + ("?" + query if query else ""), status_code=308)

    def page():
        return FileResponse(index, media_type="text/html")

    for path in redirects:
        app.add_api_route(path, canonical_page, methods=["GET", "HEAD"], include_in_schema=False)
    for path in set(redirects.values()):
        app.add_api_route(path, page, methods=["GET", "HEAD"], include_in_schema=False)
    app.mount("/assets", StaticFiles(directory=frontend / "assets"), name="client-assets")


# Translate expected domain and request failures into stable HTTP responses; do not expose server tracebacks to the browser.
def add_error_handlers(app):
    def error(status, message, **fields):
        return JSONResponse({"error": message, **fields}, status_code=status)

    @app.exception_handler(HTTPException)
    async def http_error(request, exc):
        return JSONResponse({"error": exc.detail}, status_code=exc.status_code, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def malformed(request, exc):
        # Include the field locations without reflecting submitted research or credentials.
        return error(422, "Invalid request.", fields=[list(item["loc"]) for item in exc.errors()])

    @app.exception_handler(WatchValidation)
    async def watch_validation(request, exc):
        return error(422, str(exc), checks=exc.checks)

    @app.exception_handler(JobConflict)
    @app.exception_handler(Conflict)
    @app.exception_handler(ConfigurationConflict)
    @app.exception_handler(ConflictError)
    async def conflict(request, exc):
        return error(409, str(exc))

    @app.exception_handler(ItemNotFound)
    @app.exception_handler(KeyError)
    @app.exception_handler(FileNotFoundError)
    async def missing(request, exc):
        return error(404, "The requested record or file could not be found.")

    @app.exception_handler(ValueError)
    async def invalid(request, exc):
        message = str(exc)
        hub_conflict = request.url.path.startswith("/hub/") and message.startswith(
            ("Expected revision", "Another ", "The review makes no changes", "This source is already saved"))
        return error(409 if hub_conflict else 400, message)

    @app.exception_handler(RuntimeError)
    async def unavailable(request, exc):
        return error(503, str(exc))

    @app.exception_handler(psycopg.OperationalError)
    async def offline(request, exc):
        return error(503, "PostgreSQL is unavailable.")
