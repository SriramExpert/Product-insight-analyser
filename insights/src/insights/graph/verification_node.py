import re
from difflib import SequenceMatcher

from insights.analysis.confidence import confidence
from insights.core.models import EntailmentOutput, Evidence, Finding, FindingDraft


def match_quote(quote, text):
    if quote in text:
        return quote
    words = list(re.finditer(r"\S+", text))
    size = len(quote.split())
    normalized = " ".join(quote.split())
    best, best_score = None, 0.0
    for length in range(max(1, size - 1), size + 2):
        for start in range(len(words) - length + 1):
            candidate = text[words[start].start() : words[start + length - 1].end()]
            score = SequenceMatcher(None, normalized, " ".join(candidate.split())).ratio()
            if score > best_score:
                best, best_score = candidate, score
    return best if best_score >= 0.9 else None


def numbers_supported(claim, quotes):
    pattern = r"(?<!\w)(?:\d{4}-\d{2}-\d{2}|(?:[$£€]\s*)?[+-]?\d[\d,]*(?:\.\d+)?(?:\s*%|\s*(?:USD|GBP|EUR|CAD|AUD|million|billion|thousand))?)"

    def normalize(n):
        return re.sub(r"[\s,]", "", n).lower()

    found = {normalize(n) for n in re.findall(pattern, quotes)}
    return all(normalize(n) in found for n in re.findall(pattern, claim))


def deterministic(drafts, repo, run_id):
    docs = {d.id: d for d in repo.documents(run_id)}
    candidates = []
    draft_keys = {d["key"] for d in drafts if d["kind"] != "opportunity"}
    for raw in drafts:
        draft = FindingDraft.model_validate(raw)
        items = []
        for citation in draft.citations:
            chunk = repo.chunk(run_id, citation.chunk_id)
            if chunk is None or docs[chunk.document_id].status != "kept":
                break
            quote = match_quote(citation.quote, chunk.text)
            if quote is None:
                break
            items.append(
                Evidence(
                    run_id=run_id,
                    chunk_id=chunk.id,
                    document_id=chunk.document_id,
                    quote=quote,
                    topic=draft.kind,
                )
            )
        if len(items) != len(draft.citations) or not items:
            continue
        if draft.kind == "opportunity" and (
            len({docs[e.document_id].domain for e in items}) < 2
            or not (set(draft.derived_from) & draft_keys)
        ):
            continue
        if not numbers_supported(
            " ".join([draft.title, draft.summary, draft.risks]), " ".join(e.quote for e in items)
        ):
            continue
        evidence = [repo.save_evidence(e) for e in items]
        candidates.append(
            Finding(
                **draft.model_dump(exclude={"citations"}), evidence_ids=[e.id for e in evidence]
            )
        )
    return candidates


def verification_node(state, runtime):
    repo, run_id = runtime.repo, state["run_id"]
    candidates = deterministic(state.get("findings", []), repo, run_id)
    evidence = {e.id: e for e in repo.evidence(run_id)}
    docs = {d.id: d for d in repo.documents(run_id)}
    warnings = list(state.get("warnings", []))
    verified = []
    if candidates:
        payload = {
            "brief": state["brief"],
            "findings": [
                {
                    "key": f.key,
                    "title": f.title,
                    "summary": f.summary,
                    "risks": f.risks,
                    "quotes": [evidence[i].quote for i in f.evidence_ids],
                }
                for f in candidates
            ],
        }
        output = runtime.llm.generate("verification", payload, EntailmentOutput)
        # Missing/duplicate verdicts fail closed.
        verdicts = {
            v.key: v for v in output.verdicts if sum(x.key == v.key for x in output.verdicts) == 1
        }
        for finding in candidates:
            verdict = verdicts.get(finding.key)
            if not verdict or verdict.status == "unsupported":
                continue
            supporting = [docs[evidence[i].document_id] for i in finding.evidence_ids]
            finding.confidence_score, finding.confidence_label = confidence(
                supporting,
                verdict.status,
                runtime.settings.confidence_weights,
                trends_missing=finding.kind == "trend"
                and any("trends unavailable" in w.lower() for w in warnings),
            )
            finding.verified = True
            finding.notes = (
                "Evidence only partially supports generalization; interpret narrowly."
                if verdict.status == "partial"
                else ""
            )
            flags = sorted({flag for d in supporting for flag in d.meta.get("source_flags", [])})
            if flags:
                finding.notes += " Source limitations: " + ", ".join(flags) + "."
            verified.append(finding)
        supported_keys = {f.key for f in verified if f.kind != "opportunity"}
        verified = [
            f for f in verified if f.kind != "opportunity" or set(f.derived_from) & supported_keys
        ]
    # A resumed/repeated pass must never leave previously accepted but now rejected findings active.
    for old in repo.findings(run_id):
        old.verified = False
        repo.save_finding(run_id, old)
    for finding in verified:
        repo.save_finding(run_id, finding)
    updates = {
        "verified": [f.model_dump() for f in verified],
        "warnings": warnings,
        "next_node": "report",
    }
    if len(verified) < runtime.settings.min_verified_findings:
        warnings.append("Limited evidence: fewer verified findings than the configured minimum.")
        if state.get("loops", 0) < runtime.settings.max_loops and not state.get("halted"):
            plan = dict(state["plan"])
            gaps = [
                kind
                for kind in ["trend", "competitor", "pain_point", "opportunity"]
                if not any(f.kind == kind for f in verified)
            ]
            plan["search_queries"] = [
                f"{runtime.brief.product} {runtime.brief.target_region} {kind} evidence"
                for kind in gaps
            ] or [f"{runtime.brief.product} {runtime.brief.target_region} independent evidence"]
            updates |= {"plan": plan, "loops": state.get("loops", 0) + 1, "next_node": "research"}
    updates["warnings"] = list(dict.fromkeys(warnings))
    return updates
