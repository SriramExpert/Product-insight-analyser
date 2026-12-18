import json
from pathlib import Path
from typing import Annotated

import typer

from insights.core.models import Brief
from insights.core.settings import get_settings, read_config
from insights.graph.build import execute, repository
from insights.storage.db import initialize, make_engine

app = typer.Typer(
    no_args_is_help=True,
    help="Evidence-first market research. Use --fixture for fully offline runs.",
)
db = typer.Typer()
app.add_typer(db, name="db")


@db.command("init")
def db_init():
    """Create local PostgreSQL tables and the pgvector index."""
    settings = get_settings()
    initialize(make_engine(settings.database_url))
    typer.echo("PostgreSQL schema initialized (pgvector, 768 dimensions).")


@app.command()
def run(
    brief: Annotated[Path | None, typer.Option(help="JSON-compatible YAML brief")] = None,
    dry_run: bool = False,
    fixture: bool = False,
    max_usd: float | None = None,
    resume: Annotated[str | None, typer.Option(help="Resume an existing run ID")] = None,
):
    settings = get_settings()
    parsed = Brief.model_validate(read_config(brief)) if brief else None
    if parsed is None and resume is None:
        raise typer.BadParameter(
            "Provide --brief with product, industry, target_region and goal, or --resume"
        )
    if max_usd is not None:
        if max_usd <= 0:
            raise typer.BadParameter("--max-usd must be positive")
        settings.max_usd_per_run = max_usd
        if parsed:
            parsed.budget.max_usd = max_usd
    if dry_run:
        if parsed is None:
            raise typer.BadParameter("--dry-run requires --brief")
        # Stub planner: never calls Gemini, collectors, embeddings or BigQuery.
        estimate_in = min(settings.max_tokens_per_run, 7 * settings.max_input_tokens)
        estimate_out = min(
            max(0, settings.max_tokens_per_run - estimate_in), 7 * settings.max_output_tokens
        )
        model = settings.gemini_model_fast
        rates = settings.pricing.get(model)
        estimate = (
            (estimate_in * rates["input"] + estimate_out * rates.get("output", 0)) / 1e6
            if rates
            else None
        )
        typer.echo(
            json.dumps(
                {
                    "dry_run": True,
                    "network_calls": 0,
                    "query": f"{parsed.product} {parsed.target_region} {parsed.goal}",
                    "max_docs": min(parsed.budget.max_docs, settings.max_total_docs),
                    "max_docs_per_source": settings.max_docs_per_source,
                    "estimated_token_upper_bound": estimate_in + estimate_out,
                    "estimated_usd": estimate,
                    "estimate_note": "Seven-call fast-model upper bound, excludes embeddings/BigQuery; configure verified prices for a numeric estimate.",
                    "hard_usd_cap": min(parsed.budget.max_usd, settings.max_usd_per_run),
                },
                indent=2,
            )
        )
        return
    try:
        report = execute(settings, parsed, fixture=fixture, run_id=resume)
    except Exception as exc:
        typer.echo(f"Run failed: {type(exc).__name__}: {exc}", err=True)
        raise typer.Exit(1) from exc
    typer.echo(f"Run: {report['run_id']}")
    typer.echo(f"Verified findings: {len(report['findings'])}")
    typer.echo(f"Run cost: ${report['cost']['cost_usd']:.6f}")
    typer.echo(f"Reports: {settings.reports_dir / report['run_id']}")
    for warning in report["warnings"]:
        typer.echo(f"Warning: {warning}")


@app.command()
def report(run_id: Annotated[str, typer.Option()], format: str = "md", fixture: bool = False):
    """Print a stored report."""
    if format not in {"md", "json"}:
        raise typer.BadParameter("--format must be md or json")
    row = repository(get_settings(), fixture).report(run_id)
    if row is None:
        raise typer.BadParameter("Report not found")
    typer.echo(row["markdown"] if format == "md" else json.dumps(row["json"], indent=2))


@app.command()
def cost(run_id: Annotated[str, typer.Option()], fixture: bool = False):
    """Print persisted run cost and every call/reservation/reconciliation."""
    repo = repository(get_settings(), fixture)
    if repo.run(run_id) is None:
        raise typer.BadParameter("Run not found")
    typer.echo(
        json.dumps(
            {"total": repo.cost(run_id).model_dump(), "calls": repo.call_log(run_id)},
            indent=2,
            default=str,
        )
    )


@app.command()
def serve(fixture: bool = False, port: int = 8000):
    """Serve the local-only API."""
    import uvicorn

    from insights.api.main import create_app

    uvicorn.run(create_app(fixture=fixture), host="127.0.0.1", port=port)


if __name__ == "__main__":
    app()
