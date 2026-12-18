import asyncio
import json

from insights.collectors.base import Limits, SafeFetcher
from insights.collectors.patents import PatentsCollector
from insights.collectors.public_data import PublicDataCollector
from insights.collectors.reddit import RedditCollector
from insights.collectors.rss_news import RSSCollector
from insights.collectors.trends import TrendsCollector
from insights.collectors.web import WebCollector
from insights.core.models import Document, Plan, RawDocument
from insights.core.settings import ROOT, read_config
from insights.processing.chunk import chunk_document
from insights.processing.clean import clean, redact
from insights.processing.dedupe import Deduper, content_hash, normalize_url
from insights.processing.filter import keep
from insights.processing.verify_source import verify_source


async def collect_live(runtime, plan, remaining):
    settings, brief = runtime.settings, runtime.brief
    fetcher = SafeFetcher(settings)
    discovered = []
    rss = RSSCollector(fetcher, brief, settings.rss_feeds, discovered)
    web = WebCollector(fetcher, brief.competitor_seeds, discovered)
    collectors = [
        rss,
        RedditCollector(settings),
        TrendsCollector(settings, brief.target_region),
        PatentsCollector(
            settings, brief, budget=runtime.budget, repo=runtime.repo, run_id=runtime.llm.run_id
        ),
        PublicDataCollector(fetcher, brief.public_data_urls),
    ]
    warnings = []

    async def collect_one(collector, allocation):
        if allocation == 0:
            return []
        limits = Limits(min(settings.max_docs_per_source, allocation), allocation)
        try:
            result = await collector.collect(plan, limits)
            warnings.extend(collector.warnings)
            return result[: limits.max_docs_per_source]
        except Exception as exc:
            warnings.append(
                f"{collector.name} failed ({type(exc).__name__}); other sources continue"
            )
            return []

    try:
        allocations = [remaining // 6 + (1 if i < remaining % 6 else 0) for i in range(6)]
        batches = await asyncio.gather(
            *(collect_one(c, allocations[i]) for i, c in enumerate(collectors))
        )
        # Web URL discovery depends on RSS; all other collectors are independent.
        batches.append(await collect_one(web, allocations[5]))
    finally:
        await fetcher.close()
    # Round-robin prevents one verbose source from consuming the entire document allowance.
    docs = []
    while any(batches) and len(docs) < remaining:
        for batch in batches:
            if batch and len(docs) < remaining:
                docs.append(batch.pop(0))
    return docs, warnings


def research_node(state, runtime):
    settings, brief, repo = runtime.settings, runtime.brief, runtime.repo
    plan = Plan.model_validate(state["plan"])
    existing = repo.documents(state["run_id"])
    remaining = max(0, min(brief.budget.max_docs, settings.max_total_docs) - len(existing))
    warnings = list(state.get("warnings", []))
    if runtime.fixture:
        data = read_config(ROOT / "tests/fixtures/dental.json")
        raw_docs = [RawDocument.model_validate(d) for d in data["documents"]][:remaining]
        warnings.append(
            "Synthetic offline fixture data; not real market research or client-ready recommendations."
        )
        warnings.append(
            "trends unavailable: simulated failing source; confidence reduced for trend findings."
        )
    elif remaining:
        raw_docs, source_warnings = asyncio.run(collect_live(runtime, plan, remaining))
        warnings.extend(source_warnings)
    else:
        raw_docs = []
        warnings.append("Document cap reached; no additional collection permitted.")
    deduper = Deduper()
    known_urls = {d.url_norm for d in existing}
    for doc in existing:
        deduper.duplicate(doc.url, doc.content)
    tiers = read_config(ROOT / "config/source_tiers.yaml")
    for raw in raw_docs:
        raw.content, raw.title = clean(raw.content), clean(raw.title)
        raw.author = None  # Personal author identifiers are intentionally not retained.
        raw.meta = json.loads(redact(json.dumps(raw.meta)))
        raw.url = redact(raw.url)
        if normalize_url(raw.url) in known_urls:
            continue
        duplicate = deduper.duplicate(raw.url, raw.content)
        accepted, score = keep(
            raw,
            plan.search_queries + plan.news_keywords,
            settings.min_document_chars,
            brief.max_age_months,
        )
        domain, tier, flags = verify_source(raw, tiers)
        raw.meta["source_flags"] = flags
        doc = Document(
            **raw.model_dump(),
            run_id=state["run_id"],
            domain=domain,
            tier=tier,
            url_norm=normalize_url(raw.url),
            content_hash=content_hash(raw.content),
            relevance_score=score,
            status="duplicate" if duplicate else "kept" if accepted else "filtered",
        )
        repo.save_document(doc)
        known_urls.add(doc.url_norm)
    # Also finish embedding documents persisted before an interrupted/budget-stopped attempt.
    for doc in repo.documents(state["run_id"]):
        if doc.status != "kept":
            continue
        chunks = chunk_document(doc, settings.chunk_tokens, settings.chunk_overlap)
        vectors = runtime.embeddings.embed([c.text for c in chunks])
        for chunk, vector in zip(chunks, vectors, strict=True):
            chunk.embedding = vector
            repo.save_chunk(chunk)
    return {
        "doc_ids": [d.id for d in repo.documents(state["run_id"]) if d.status == "kept"],
        "warnings": list(dict.fromkeys(warnings)),
        "next_node": "analysis",
    }
