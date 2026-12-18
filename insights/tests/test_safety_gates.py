import asyncio
from collections import Counter

import httpx
import pytest

from insights.analysis.retrieval import retrieve
from insights.collectors.base import Limits, SafeFetcher, SourceUnavailable
from insights.collectors.public_data import PublicDataCollector
from insights.core.budget import Budget, BudgetExceeded
from insights.core.models import EntailmentOutput, Synthesis
from insights.graph.build import execute, repository, runtime_for
from insights.graph.verification_node import deterministic
from insights.llm.fake import FakeGemini
from insights.processing.verify_source import independent_domain


def test_same_parent_domain_is_not_independent():
    assert independent_domain("blog.vendor.com") == independent_domain("news.vendor.com")
    assert independent_domain("blog.clinic.co.uk") == "clinic.co.uk"


def test_unsupported_entailment_drops_claims(settings, brief, monkeypatch):
    original = FakeGemini.generate

    def generate(self, purpose, payload, schema, tier="fast"):
        if schema is EntailmentOutput:
            return EntailmentOutput(
                verdicts=[{"key": f["key"], "status": "unsupported"} for f in payload["findings"]]
            )
        return original(self, purpose, payload, schema, tier)

    monkeypatch.setattr(FakeGemini, "generate", generate)
    report = execute(settings, brief, fixture=True)
    assert not report["findings"] and not report["executive_summary"]


def test_synthesis_cannot_introduce_new_claims(settings, brief, monkeypatch):
    original = FakeGemini.generate

    def generate(self, purpose, payload, schema, tier="fast"):
        if schema is Synthesis:
            return Synthesis(
                items=[
                    {"text": "The market is worth $999 billion.", "finding_keys": ["opportunity"]}
                ]
            )
        return original(self, purpose, payload, schema, tier)

    monkeypatch.setattr(FakeGemini, "generate", generate)
    report = execute(settings, brief, fixture=True)
    assert report["executive_summary"]
    assert all("999" not in item["text"] for item in report["executive_summary"])


def test_single_domain_opportunity_is_dropped(settings, brief):
    report = execute(settings, brief, fixture=True)
    repo = repository(settings, True)
    e = report["evidence"][0]
    drafts = [
        {
            "key": "trend",
            "kind": "trend",
            "title": "Booking",
            "summary": e["quote"],
            "citations": [{"chunk_id": e["chunk_id"], "quote": e["quote"]}],
        },
        {
            "key": "opp",
            "kind": "opportunity",
            "title": "Booking",
            "summary": e["quote"],
            "derived_from": ["trend"],
            "citations": [{"chunk_id": e["chunk_id"], "quote": e["quote"]}],
        },
    ]
    assert [f.kind for f in deterministic(drafts, repo, report["run_id"])] == ["trend"]


def test_budget_stop_produces_partial_report(settings, brief, monkeypatch):
    original = FakeGemini.generate

    def generate(self, purpose, payload, schema, tier="fast"):
        if purpose == "analysis":
            raise BudgetExceeded("Test budget exhausted")
        return original(self, purpose, payload, schema, tier)

    monkeypatch.setattr(FakeGemini, "generate", generate)
    report = execute(settings, brief, fixture=True)
    repo = repository(settings, True)
    assert report["findings"] == []
    assert repo.run(report["run_id"])["status"] == "partial"
    assert "Test budget exhausted" in report["warnings"]


def test_retrieval_caps(settings, brief):
    report = execute(settings, brief, fixture=True)
    repo = repository(settings, True)
    runtime = runtime_for(settings, brief, repo, report["run_id"], True)
    chunks = retrieve(
        runtime.store,
        repo,
        runtime.embeddings,
        report["run_id"],
        "dental booking",
        max_docs=2,
        max_chunks=3,
    )
    counts = Counter(c.document_id for c in chunks)
    assert len(chunks) <= 3 and len(counts) <= 2 and all(n <= 3 for n in counts.values())


def test_source_restrictions_and_redirect_robots(settings):
    seen = []

    def handler(request):
        seen.append(str(request.url))
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /blocked")
        if request.url.path == "/redirect":
            return httpx.Response(302, headers={"location": "/blocked"})
        return httpx.Response(200, text="Subscribe to continue")

    async def scenario():
        fetcher = SafeFetcher(settings, transport=httpx.MockTransport(handler))
        for path in ["redirect", "paywall"]:
            with pytest.raises(SourceUnavailable):
                await fetcher.fetch(f"https://example.org/{path}")
        assert "https://example.org/blocked" not in seen
        with pytest.raises(SourceUnavailable):
            await fetcher.fetch("file:///secret")
        await fetcher.close()

    asyncio.run(scenario())


def test_public_json_collection(settings):
    def handler(request):
        return httpx.Response(
            200,
            text="User-agent: *\nAllow: /"
            if request.url.path == "/robots.txt"
            else '{"dental_clinics": 10}',
        )

    async def scenario():
        fetcher = SafeFetcher(settings, transport=httpx.MockTransport(handler))
        collector = PublicDataCollector(fetcher, ["https://gov.example/data.json"])
        docs = await collector.collect(None, Limits(1, 1))
        assert docs[0].kind == "gov" and "10" in docs[0].content
        await fetcher.close()

    asyncio.run(scenario())


def test_budget_external_charge_shares_cap():
    budget = Budget(0.01, 1000, {})
    budget.record(100, 0, 0.009)
    with pytest.raises(BudgetExceeded):
        budget.reserve_external(0.002)
    assert budget.snapshot.cost_usd == 0.009


def test_all_claim_bearing_report_fields_cited(settings, brief):
    report = execute(settings, brief, fixture=True)
    claims = report["findings"] + report["executive_summary"] + report["regulatory_notes"]
    citation_coverage = sum(bool(claim["evidence_ids"]) for claim in claims) / len(claims)
    assert citation_coverage >= 0.95
    assert all(f["verified"] for f in report["findings"])
