from typing import Protocol

from insights.collectors.base import SourceUnavailable
from insights.core.models import RawDocument
from insights.llm.cache import DiskCache


class TrendsProvider(Protocol):
    async def interest(self, terms: list[str], geo: str) -> list[dict]: ...


class PytrendsProvider:
    async def interest(self, terms, geo):
        raise SourceUnavailable(
            "Pytrends unavailable: unofficial client is outside the approved dependency list; verify availability before enabling"
        )


class OfficialTrendsProvider:
    """Access-dependent adapter; inject an approved official API client, never guess an endpoint.

    Callback returns [{term, dates: [ISO date], values: [number], url: str}].
    """

    def __init__(self, query=None):
        self.query = query

    async def interest(self, terms, geo):
        if self.query is None:
            raise SourceUnavailable(
                "Official Trends access/client not configured; verify API access before enabling"
            )
        return await self.query(terms=terms, geo=geo)


class TrendsCollector:
    name = "trends"

    def __init__(self, settings, region, provider=None):
        self.settings, self.region = settings, region
        self.provider = provider or (
            PytrendsProvider()
            if settings.trends_provider == "pytrends"
            else OfficialTrendsProvider()
        )
        self.cache = DiskCache(settings.data_dir / "cache/trends")
        self.warnings = []

    async def collect(self, plan, limits):
        key = f"{type(self.provider).__name__}:{self.region}:{plan.trends_terms[:5]}"
        series = self.cache.get(key, max(86400, self.settings.cache_ttl_hours * 3600))
        if series is None:
            try:
                series = await self.provider.interest(plan.trends_terms[:5], self.region)
                self.cache.put(key, series)
            except Exception as exc:
                self.warnings.append(f"trends unavailable: {exc}")
                return []
        docs = []
        for entry in series[: min(5, limits.max_docs_per_source)]:
            if len(entry["dates"]) != len(entry["values"]):
                raise ValueError("Trends dates/values length mismatch")
            docs.append(
                RawDocument(
                    url=entry["url"],
                    title=f"Search interest for {entry['term']}",
                    kind="trends",
                    content=f"Search interest for {entry['term']} in {self.region}. Relative index, not market size. "
                    + str(list(zip(entry["dates"], entry["values"], strict=True))),
                    meta={"series": entry, "organization": "Google Trends"},
                )
            )
        return docs
