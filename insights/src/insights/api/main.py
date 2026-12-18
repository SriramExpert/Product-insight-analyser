from uuid import UUID

from fastapi import BackgroundTasks, FastAPI, HTTPException, Query
from fastapi.responses import PlainTextResponse
from sqlalchemy import text

from insights.core.models import Brief
from insights.core.settings import get_settings
from insights.graph.build import execute, repository


def create_app(settings=None, fixture=False):
    settings = settings or get_settings()
    app = FastAPI(title="INSIGHTS", version="0.1.0")
    repo = repository(settings, fixture)
    app.state.repo = repo

    @app.get("/health")
    def health():
        try:
            with repo.engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return {"status": "ok", "mode": "fixture" if fixture else "live"}
        except Exception:
            raise HTTPException(
                503, "Database unavailable; start PostgreSQL and run insights db init"
            ) from None

    def background(run_id):
        try:
            execute(settings, fixture=fixture, run_id=run_id, repo=repo)
        except Exception as exc:
            repo.update_run(run_id, status="failed", error=type(exc).__name__)

    @app.post("/runs", status_code=202)
    def start(brief: Brief, tasks: BackgroundTasks):
        if not fixture:
            try:
                settings.require_live()
            except ValueError as exc:
                raise HTTPException(503, str(exc)) from exc
        run_id = repo.new_run(brief)
        tasks.add_task(background, run_id)
        return {"run_id": run_id}

    @app.get("/runs/{run_id}")
    def status(run_id: UUID):
        row = repo.run(str(run_id))
        if row is None:
            raise HTTPException(404, "Run not found")
        return {
            "run_id": row["id"],
            "status": row["status"],
            "progress": row["progress"],
            "cost": repo.cost(str(run_id)).model_dump(),
            "error": row["error"],
        }

    @app.get("/runs/{run_id}/report")
    def report(run_id: UUID, format: str = Query("json", pattern="^(md|json)$")):
        if repo.run(str(run_id)) is None:
            raise HTTPException(404, "Run not found")
        row = repo.report(str(run_id))
        if row is None:
            raise HTTPException(409, "Report not ready")
        return PlainTextResponse(row["markdown"]) if format == "md" else row["json"]

    return app


app = create_app()
