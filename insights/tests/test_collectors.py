import asyncio
from types import SimpleNamespace

import httpx
import pytest

from insights.collectors.base import Limits, SafeFetcher, SourceUnavailable
from insights.collectors.patents import PatentsCollector
from insights.collectors.rss_news import RSSCollector
from insights.collectors.trends import TrendsCollector
from insights.core.budget import Budget
from insights.core.models import Plan
from insights.core.settings import ROOT
from insights.graph.build import repository


def test_robots_redirect_cache_and_pii(settings):
    hits = []

    def handler(request):
        hits.append(str(request.url))
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /private")
        return httpx.Response(200, text="The public report contact is test@example.org")

    async def scenario():
        fetcher = SafeFetcher(settings, transport=httpx.MockTransport(handler))
        with pytest.raises(SourceUnavailable):
            await fetcher.fetch("https://example.org/private")
        first = await fetcher.fetch("https://example.org/report")
        assert "test@example.org" not in first
        assert await fetcher.fetch("https://example.org/report") == first
        assert hits.count("https://example.org/report") == 1
        await fetcher.close()

    asyncio.run(scenario())


def test_rss_fixture(settings, brief):
    def handler(request):
        return httpx.Response(
            200,
            text="User-agent: *\nAllow: /"
            if request.url.path == "/robots.txt"
            else (ROOT / "tests/fixtures/news.xml").read_text(),
        )

    async def scenario():
        fetcher = SafeFetcher(settings, transport=httpx.MockTransport(handler))
        collector = RSSCollector(fetcher, brief, ["https://feed.example/rss"])
        docs = await collector.collect(Plan(search_queries=[]), Limits(1, 1))
        assert len(docs) == 1 and docs[0].published_at.year == 2026
        await fetcher.close()

    asyncio.run(scenario())


def test_trends_failure_is_warning(settings):
    collector = TrendsCollector(settings, "US")
    assert (
        asyncio.run(collector.collect(Plan(search_queries=[], trends_terms=["AI"]), Limits(5, 5)))
        == []
    )
    assert "trends unavailable" in collector.warnings[0]


def test_patents_dry_run_and_bytes_cap(settings, brief):
    calls = []

    def query(sql, job_config):
        calls.append((job_config.dry_run, job_config.maximum_bytes_billed))
        return SimpleNamespace(total_bytes_processed=10, result=lambda: [])

    repo = repository(settings, True)
    run_id = repo.new_run(brief)
    budget = Budget(1, 10000, {"bigquery": {"input": 0.00001}})
    collector = PatentsCollector(
        settings,
        brief,
        client=SimpleNamespace(query=query),
        budget=budget,
        repo=repo,
        run_id=run_id,
    )
    plan = Plan(search_queries=[], patent_keywords=["booking"], patent_cpc=["G06"])
    assert asyncio.run(collector.collect(plan, Limits(1, 1))) == []
    assert calls == [(True, settings.bq_max_bytes_billed), (False, settings.bq_max_bytes_billed)]
    collector.client = SimpleNamespace(
        query=lambda *a, **kw: SimpleNamespace(
            total_bytes_processed=settings.bq_max_bytes_billed + 1
        )
    )
    with pytest.raises(ValueError):
        collector.dry_run = True
        asyncio.run(collector.collect(plan, Limits(1, 1)))
