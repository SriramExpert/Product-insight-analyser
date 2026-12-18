from types import SimpleNamespace

import pytest

from insights.core.budget import Budget, BudgetExceeded
from insights.core.models import Plan
from insights.graph.build import repository
from insights.llm.client import VertexClient
from insights.llm.embeddings import Embeddings


def test_budget_prevents_overspend_and_unknown_price():
    budget = Budget(0.01, 10000, {"model": {"input": 1, "output": 2}})
    cost = budget.check("model", 1000, 1000)
    budget.record(1000, 1000, cost)
    assert budget.snapshot.cost_usd == 0.003
    with pytest.raises(BudgetExceeded):
        budget.check("model", 9000, 9000)
    with pytest.raises(ValueError):
        budget.check("unknown", 1, 1)


def test_vertex_schema_cache_and_cost_ledger(settings, brief):
    settings.live_enabled = True
    settings.pricing_confirmed = True
    settings.google_cloud_project = "test-project"
    settings.gemini_model_fast = settings.gemini_model_lite = "configured-test-model"
    settings.embedding_model = "configured-test-embedding"
    settings.pricing = {
        "configured-test-model": {"input": 1, "output": 2},
        "configured-test-embedding": {"input": 1},
    }
    repo = repository(settings, fixture=True)
    run_id = repo.new_run(brief)
    seen = []

    def generate(**kwargs):
        seen.append(kwargs)
        return SimpleNamespace(
            parsed={"search_queries": ["dental US"]},
            text=None,
            usage_metadata=SimpleNamespace(
                prompt_token_count=100, candidates_token_count=20, thoughts_token_count=0
            ),
        )

    sdk = SimpleNamespace(models=SimpleNamespace(generate_content=generate))
    budget = Budget(1, 200000, settings.pricing)
    client = VertexClient(settings, budget, repo, run_id, sdk=sdk)
    first = client.generate("plan", {"brief": brief.model_dump()}, Plan)
    second = client.generate("plan", {"brief": brief.model_dump()}, Plan)
    assert first == second and len(seen) == 1
    assert seen[0]["config"].response_mime_type == "application/json"
    assert budget.snapshot.cost_usd == pytest.approx(0.00014)
    assert repo.cost(run_id).cost_usd == pytest.approx(0.00014)


def test_embeddings_are_cached_by_model_task_and_content(settings, brief):
    repo = repository(settings, fixture=True)
    run_id = repo.new_run(brief)
    embeddings = Embeddings(settings, Budget(1, 10000, {}), repo, run_id, fixture=True)
    first = embeddings.embed(["dental receptionist"])
    embeddings.fake_vector = lambda text: (_ for _ in ()).throw(AssertionError("cache miss"))
    assert first == embeddings.embed(["dental receptionist"])
    assert len(first[0]) == 768
