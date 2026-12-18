import json

from insights.analysis.retrieval import retrieve
from insights.analysis.trend_math import summarize
from insights.core.models import AnalysisOutput


def analysis_node(state, runtime):
    drafts = []
    docs = {d.id: d for d in runtime.repo.documents(state["run_id"])}
    numeric = []
    for doc in docs.values():
        if doc.kind == "trends" and doc.status == "kept" and "series" in doc.meta:
            series = doc.meta["series"]
            numeric.append(
                {
                    "document_id": doc.id,
                    "term": series["term"],
                    **summarize(series["dates"], series["values"]),
                }
            )
    for kind in ["trend", "competitor", "pain_point", "opportunity"]:
        selected = retrieve(
            runtime.store,
            runtime.repo,
            runtime.embeddings,
            state["run_id"],
            f"{runtime.brief.product} {runtime.brief.industry} {runtime.brief.target_region} {kind}",
        )
        if not selected:
            continue
        payload = {
            "brief": state["brief"],
            "kind": kind,
            "numeric_trends": numeric,
            "prior_findings": drafts if kind == "opportunity" else [],
            "chunks": [],
        }
        # Honor the context cap after MMR; keep complete chunks and their exact IDs.
        for chunk in selected:
            doc = docs[chunk.document_id]
            item = {
                "id": chunk.id,
                "text": chunk.text,
                "url": doc.url,
                "title": doc.title,
                "domain": doc.domain,
                "tier": doc.tier,
                "topics": doc.meta.get("topics", []),
                "published_at": str(doc.published_at),
            }
            candidate = payload | {"chunks": payload["chunks"] + [item]}
            if len(json.dumps(candidate).encode()) > runtime.settings.max_input_tokens - 6000:
                break
            payload = candidate
        if not payload["chunks"]:
            continue
        output = runtime.llm.generate(
            "analysis",
            payload,
            AnalysisOutput,
            tier="pro" if kind == "opportunity" and runtime.settings.use_pro else "fast",
        )
        allowed_ids = {c["id"] for c in payload["chunks"]}
        existing_keys = {f["key"] for f in drafts}
        for finding in output.findings:
            if (
                finding.kind != kind
                or finding.key in existing_keys
                or any(c.chunk_id not in allowed_ids for c in finding.citations)
            ):
                continue
            drafts.append(finding.model_dump())
            existing_keys.add(finding.key)
        # Persist intermediate findings to retain useful work if later topic calls fail.
        runtime.repo.update_run(
            state["run_id"], state=state | {"findings": drafts, "next_node": "analysis"}
        )
    return {"findings": drafts, "demand_signals": numeric, "next_node": "verification"}
