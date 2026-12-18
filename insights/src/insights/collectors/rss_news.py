from datetime import datetime, timezone
from urllib.parse import urlencode

import feedparser
from bs4 import BeautifulSoup

from insights.core.models import RawDocument
from insights.processing.clean import clean


class RSSCollector:
    name = "rss"

    def __init__(self, fetcher, brief, feeds=(), discovered=None):
        self.fetcher, self.brief, self.feeds = fetcher, brief, feeds
        self.discovered = discovered if discovered is not None else []
        self.warnings = []

    async def collect(self, plan, limits):
        region = self.brief.target_region
        geo = region if region in {"US", "GB", "CA", "AU"} else "US"
        feeds = list(self.feeds) + [
            "https://news.google.com/rss/search?"
            + urlencode({"q": f"{q} {region}", "hl": "en", "gl": geo, "ceid": f"{geo}:en"})
            for q in plan.search_queries
        ]
        docs = []
        for url in feeds:
            if len(docs) >= limits.max_docs_per_source:
                break
            try:
                parsed = feedparser.parse(await self.fetcher.fetch(url))
                for entry in parsed.entries[: limits.max_docs_per_source - len(docs)]:
                    link = entry.get("link", "")
                    if not link.startswith(("http://", "https://")):
                        continue
                    self.discovered.append(link)
                    date = entry.get("published_parsed")
                    docs.append(
                        RawDocument(
                            url=link,
                            title=clean(entry.get("title", "")),
                            kind="rss",
                            content=clean(
                                BeautifulSoup(entry.get("summary", ""), "html.parser").get_text(" ")
                            ),
                            published_at=datetime(*date[:6], tzinfo=timezone.utc) if date else None,
                            meta={"organization": entry.get("source", {}).get("title")},
                        )
                    )
            except Exception as exc:
                self.warnings.append(f"rss: feed skipped ({type(exc).__name__})")
        return docs
