import os

import pytest

from insights.core.settings import get_settings
from insights.graph.build import build_graph, checkpointer, runtime_for
from insights.llm.fake import FakeGemini
from insights.storage.db import initialize, make_engine
from insights.storage.repo import Repository
from insights.storage.vector_store import PgVectorStore

pytestmark = pytest.mark.skipif(
    os.environ.get("INSIGHTS_TEST_POSTGRES") != "1", reason="Opt-in local PostgreSQL test"
)


def test_postgres_pgvector_and_checkpoint_resume(settings, brief, monkeypatch):
    settings.database_url = get_settings().database_url
    repo = Repository(make_engine(settings.database_url))
    initialize(repo.engine)
    initialize(repo.engine)  # Idempotent migration.
    run_id = repo.new_run(brief)
    runtime = runtime_for(settings, brief, repo, run_id, True)
    runtime.store = PgVectorStore(repo)
    initial = {
        "run_id": run_id,
        "brief": brief.model_dump(mode="json"),
        "loops": 0,
        "warnings": [],
        "findings": [],
        "verified": [],
        "fixture": True,
        "next_node": "plan",
    }
    original = FakeGemini.generate

    def fail_once(self, purpose, *args, **kwargs):
        if purpose == "verification":
            raise RuntimeError("crash before checkpoint completion")
        return original(self, purpose, *args, **kwargs)

    config = {"configurable": {"thread_id": run_id}}
    monkeypatch.setattr(FakeGemini, "generate", fail_once)
    with checkpointer(settings, False) as saver:
        graph = build_graph(runtime, saver)
        with pytest.raises(RuntimeError):
            graph.invoke(initial, config)
        assert graph.get_state(config).next == ("verification",)
    monkeypatch.setattr(FakeGemini, "generate", original)
    # New saver connection and runtime simulate a restarted process.
    runtime = runtime_for(settings, brief, repo, run_id, True)
    runtime.store = PgVectorStore(repo)
    with checkpointer(settings, False) as saver:
        graph = build_graph(runtime, saver)
        result = graph.invoke(None, config)
        assert len(result["report"]["findings"]) == 4
        assert not graph.get_state(config).next
    assert len([c for c in repo.call_log(run_id) if c["purpose"] == "plan"]) == 1
