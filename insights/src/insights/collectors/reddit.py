import asyncio
from datetime import datetime, timezone

import praw

from insights.core.models import RawDocument
from insights.llm.cache import DiskCache
from insights.processing.clean import clean


class RedditCollector:
    name = "reddit"

    def __init__(self, settings):
        self.settings = settings
        self.warnings = []
        self.cache = DiskCache(settings.data_dir / "cache/reddit")

    async def collect(self, plan, limits):
        if not self.settings.reddit_client_id or not self.settings.reddit_client_secret:
            self.warnings.append(
                "reddit: credentials absent; source skipped. Check commercial API terms before production."
            )
            return []
        if not self.settings.live_enabled:
            return []
        key = f"{plan.model_dump_json()}:{limits.max_docs_per_source}"
        cached = self.cache.get(key, self.settings.cache_ttl_hours * 3600)
        if cached is not None:
            return [RawDocument.model_validate(doc) for doc in cached]
        docs = await asyncio.to_thread(self._collect, plan, limits)
        self.cache.put(key, [doc.model_dump(mode="json") for doc in docs])
        return docs

    def _collect(self, plan, limits):
        client = praw.Reddit(
            client_id=self.settings.reddit_client_id,
            client_secret=self.settings.reddit_client_secret,
            user_agent=self.settings.reddit_user_agent,
            check_for_async=False,
            ratelimit_seconds=60,
        )
        client.read_only = True
        docs = []
        try:
            for name in plan.subreddits:
                subreddit = client.subreddit(name)
                for listing in (subreddit.new, subreddit.top):
                    for post in listing(limit=min(10, limits.max_docs_per_source - len(docs))):
                        post.comment_sort = "top"
                        post.comments.replace_more(limit=0)
                        comments = [clean(c.body) for c in post.comments[:3] if hasattr(c, "body")]
                        docs.append(
                            RawDocument(
                                url=f"https://www.reddit.com/comments/{post.id}",
                                title=clean(post.title),
                                content=clean(post.selftext + " " + " ".join(comments)),
                                kind="reddit",
                                published_at=datetime.fromtimestamp(post.created_utc, timezone.utc),
                                meta={
                                    "organization": "Reddit",
                                    "comment_sample_count": len(comments),
                                },
                            )
                        )
                        if len(docs) >= limits.max_docs_per_source:
                            return docs
        finally:
            client.close()
        return docs
