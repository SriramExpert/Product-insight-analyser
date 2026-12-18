from contextlib import contextmanager
from dataclasses import dataclass

from langgraph.graph import END, START, StateGraph

from insights.core.budget import Budget, BudgetExceeded
from insights.core.models import Brief, utcnow
from insights.graph.analysis_node import analysis_node
from insights.graph.planner import plan_node
from insights.graph.research_node import research_node
from insights.graph.state import ResearchState
from insights.graph.verification_node import verification_node
from insights.llm.client import VertexClient
from insights.llm.embeddings import Embeddings
from insights.llm.fake import FakeGemini
from insights.report.render import report_node
from insights.storage.db import initialize, make_engine
from insights.storage.locking import run_lock
from insights.storage.repo import Repository
from insights.storage.vector_store import FixtureVectorStore, PgVectorStore


@dataclass
class Runtime:
    settings: object
    brief: Brief
    repo: Repository
    llm: object
    embeddings: Embeddings
    store: object
    budget: Budget
    fixture: bool


def repository(settings, fixture=False):
    if fixture:
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        engine = make_engine(f"sqlite:///{(settings.data_dir / 'fixtures.sqlite').as_posix()}")
        initialize(engine)
    else:
        engine = make_engine(settings.database_url)
    return Repository(engine)


def runtime_for(settings, brief, repo, run_id, fixture):
    budget = Budget(
        min(brief.budget.max_usd, settings.max_usd_per_run),
        settings.max_tokens_per_run,
        settings.pricing,
        repo.cost(run_id),
    )
    llm = FakeGemini(repo, run_id) if fixture else VertexClient(settings, budget, repo, run_id)
    embeddings = Embeddings(
        settings, budget, repo, run_id, sdk=None if fixture else llm.sdk, fixture=fixture
    )
    return Runtime(
        settings,
        brief,
        repo,
        llm,
        embeddings,
        FixtureVectorStore(repo) if fixture else PgVectorStore(repo),
        budget,
        fixture,
    )


def build_graph(runtime, checkpointer=None):
    graph = StateGraph(ResearchState)

    def wrap(name, function):
        def node(state):
            run_id = state["run_id"]
            runtime.repo.update_run(run_id, status="running", progress=name)
            try:
                update = function(state, runtime)
            except BudgetExceeded as exc:
                # Preserve previously verified findings; never promote unchecked drafts.
                update = {
                    "halted": True,
                    "next_node": "report",
                    "warnings": list(dict.fromkeys(state.get("warnings", []) + [str(exc)])),
                }
            merged = state | update | {"budget": runtime.budget.snapshot.model_dump()}
            runtime.repo.update_run(run_id, state=merged)
            return merged

        return node

    nodes = {
        "plan": plan_node,
        "research": research_node,
        "analysis": analysis_node,
        "verification": verification_node,
        "report": report_node,
    }
    for name, function in nodes.items():
        graph.add_node(name, wrap(name, function))
        graph.add_conditional_edges(
            name, lambda state: state["next_node"], {**{key: key for key in nodes}, "end": END}
        )
    graph.add_conditional_edges(
        START,
        lambda state: state.get("next_node", "plan"),
        {**{key: key for key in nodes}, "end": END},
    )
    return graph.compile(checkpointer=checkpointer)


@contextmanager
def checkpointer(settings, fixture):
    if fixture:
        # Offline durable node snapshots live in the fixture SQLite repository.
        yield None
    else:
        from langgraph.checkpoint.postgres import PostgresSaver

        uri = settings.database_url.replace("postgresql+psycopg://", "postgresql://", 1)
        with PostgresSaver.from_conn_string(uri) as saver:
            saver.setup()
            yield saver


def execute(settings, brief=None, fixture=False, run_id=None, repo=None):
    from uuid import UUID

    if not fixture:
        settings.require_live()
    repo = repo or repository(settings, fixture)
    if run_id:
        run_id = str(UUID(run_id))
    else:
        if brief is None:
            raise ValueError("A brief is required for a new run")
        run_id = repo.new_run(brief)
    with run_lock(repo, settings.data_dir / "locks", run_id):
        return _execute(settings, brief, fixture, run_id, repo)


def _execute(settings, brief=None, fixture=False, run_id=None, repo=None):
    if not fixture:
        settings.require_live()
    repo = repo or repository(settings, fixture)
    if run_id:
        saved = repo.run(run_id)
        if saved is None:
            raise ValueError("Run ID not found")
        brief = Brief.model_validate(saved["brief"])
        if saved["status"] in {"completed", "partial"} and repo.report(run_id):
            return repo.report(run_id)["json"]
    else:
        if brief is None:
            raise ValueError("A brief is required for a new run")
        run_id = repo.new_run(brief)
        saved = repo.run(run_id)
    runtime = runtime_for(settings, brief, repo, run_id, fixture)
    initial = saved.get("state") or {
        "run_id": run_id,
        "brief": brief.model_dump(mode="json"),
        "plan": None,
        "doc_ids": [],
        "findings": [],
        "verified": [],
        "loops": 0,
        "warnings": [],
        "report": None,
        "halted": False,
        "fixture": fixture,
        "next_node": "plan",
    }
    try:
        with checkpointer(settings, fixture) as saver:
            graph = build_graph(runtime, saver)
            config = {"configurable": {"thread_id": run_id}, "recursion_limit": 30}
            # A Postgres checkpoint is authoritative after a crash; call invoke(None) to resume.
            checkpoint = graph.get_state(config) if saver else None
            if checkpoint and checkpoint.values and not checkpoint.next:
                result = checkpoint.values
            else:
                result = graph.invoke(None if checkpoint and checkpoint.values else initial, config)
        status = (
            "partial"
            if result.get("halted")
            or runtime.budget.snapshot.exhausted
            or len(result.get("verified", [])) < settings.min_verified_findings
            else "completed"
        )
        repo.update_run(run_id, status=status, progress="done", finished_at=utcnow(), error=None)
        return result["report"]
    except Exception as exc:
        repo.update_run(run_id, status="failed", error=type(exc).__name__)
        raise
