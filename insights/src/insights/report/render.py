import json
import re
from datetime import timezone
from pathlib import Path
from urllib.parse import urlsplit

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from insights.analysis.trend_math import mention_growth
from insights.core.budget import BudgetExceeded
from insights.core.models import Evidence, Finding, Report, Synthesis, utcnow
from insights.processing.clean import redact


def md(value):
    # Prevent source text from breaking tables or injecting active HTML/Markdown links.
    text = str(value).replace("\n", " ").replace("\r", " ")
    for char in ["\\", "`", "*", "_", "[", "]", "<", ">", "|", "#"]:
        text = text.replace(char, "\\" + char)
    return text


def safe_link(url):
    if urlsplit(url).scheme not in {"http", "https"}:
        return ""
    return (
        url.replace("(", "%28")
        .replace(")", "%29")
        .replace(" ", "%20")
        .replace("<", "%3C")
        .replace(">", "%3E")
    )


def render(report):
    env = Environment(
        loader=FileSystemLoader(Path(__file__).parent / "templates"),
        undefined=StrictUndefined,
        autoescape=False,
        trim_blocks=False,
        lstrip_blocks=True,
    )
    env.filters["md"] = md
    env.filters["safe_link"] = safe_link
    env.filters["statistics"] = format_statistics
    output = env.get_template("report.md.j2").render(report=report)
    output = "\n".join(line.rstrip() for line in output.splitlines())
    output = re.sub(r"(?m)(^\|[^\n]*\|)\n+(?=\|)", r"\1\n", output)
    return re.sub(r"\n{3,}", "\n\n", output).strip() + "\n"


def format_statistics(statistics):
    entries = []
    for key, value in statistics.items():
        if key == "document_id":
            continue
        if isinstance(value, dict):
            value = format_statistics(value)
        elif value is None:
            value = "not available"
        elif isinstance(value, float):
            value = f"{value:.4f}"
        entries.append(f"{key.replace('_', ' ')}: {value}")
    return "; ".join(entries)


def report_node(state, runtime):
    repo, run_id = runtime.repo, state["run_id"]
    verified = [Finding.model_validate(f) for f in state.get("verified", []) if f.get("verified")]
    verified.sort(key=lambda f: (f.kind != "opportunity", -f.confidence_score))
    warnings = list(state.get("warnings", []))
    summary = []
    if verified and not state.get("halted"):
        try:
            output = runtime.llm.generate(
                "synthesis",
                {"findings": [f.model_dump() for f in verified]},
                Synthesis,
                tier="pro" if runtime.settings.use_pro else "fast",
            )
            lookup = {f.key: f for f in verified}
            for item in output.items:
                if all(k in lookup for k in item.finding_keys) and any(
                    item.text == lookup[k].summary for k in item.finding_keys
                ):
                    summary.append(
                        {
                            "text": item.text,
                            "evidence_ids": sorted(
                                {i for k in item.finding_keys for i in lookup[k].evidence_ids}
                            ),
                        }
                    )
        except BudgetExceeded as exc:
            warnings.append(str(exc))
        except Exception as exc:
            warnings.append(
                f"Summary synthesis failed ({type(exc).__name__}); using verified finding text."
            )
    if not summary:
        summary = [{"text": f.summary, "evidence_ids": f.evidence_ids} for f in verified[:3]]
    docs = {d.id: d for d in repo.documents(run_id)}
    all_evidence = {e.id: e for e in repo.evidence(run_id)}
    used = {i for f in verified for i in f.evidence_ids}
    demand = []
    for signal in state.get("demand_signals", []):
        chunks = [c for c in repo.chunks(run_id) if c.document_id == signal["document_id"]]
        if not chunks:
            continue
        chunk = chunks[0]
        item = repo.save_evidence(
            Evidence(
                run_id=run_id,
                chunk_id=chunk.id,
                document_id=chunk.document_id,
                quote=chunk.text,
                topic="numeric_trends",
            )
        )
        all_evidence[item.id] = item
        used.add(item.id)
        demand.append(
            {
                "description": "Relative search interest (not market size)",
                "statistics": signal,
                "evidence_ids": [item.id],
            }
        )
    # Dataset counts are method observations, not claims of market prevalence.
    for kind, label in [
        ("rss", "News documents in the collected sample"),
        ("patent", "Patent publications in the collected sample"),
    ]:
        count = sum(d.kind == kind and d.status == "kept" for d in docs.values())
        if count:
            ages = [
                (
                    utcnow()
                    - (
                        d.published_at
                        if d.published_at.tzinfo
                        else d.published_at.replace(tzinfo=timezone.utc)
                    )
                ).days
                for d in docs.values()
                if d.kind == kind and d.status == "kept" and d.published_at
            ]
            growth_stats = mention_growth(
                sum(30 <= age < 60 for age in ages), sum(0 <= age < 30 for age in ages)
            )
            demand.append(
                {
                    "description": label,
                    "statistics": {
                        "count": count,
                        "last_30_days_vs_previous_30_days": growth_stats,
                    },
                    "evidence_ids": [],
                }
            )
    appendix = []
    for evidence_id in sorted(used):
        e = all_evidence.get(evidence_id)
        if e is None:
            raise ValueError("Report cannot contain a missing evidence ID")
        chunk = repo.chunk(run_id, e.chunk_id)
        if chunk is None or e.quote not in chunk.text:
            raise ValueError("Report contains an unverifiable evidence quote")
        d = docs[e.document_id]
        appendix.append(
            e.model_dump(mode="json")
            | {
                "url": safe_link(d.url),
                "title": d.title,
                "published_at": d.published_at.isoformat() if d.published_at else None,
                "tier": d.tier,
                "domain": d.domain,
                "source_kind": d.kind,
            }
        )
    regulatory = [
        {"text": f.summary, "evidence_ids": f.evidence_ids}
        for f in verified
        if any(
            word in (f.title + " " + f.summary).lower()
            for word in ["regulat", "hipaa", "gdpr", "privacy law"]
        )
    ]
    if not verified:
        warnings.append("Limited evidence: no claims passed all verification gates.")
    report = Report(
        run_id=run_id,
        brief=runtime.brief,
        executive_summary=summary,
        findings=verified,
        evidence=appendix,
        demand_signals=demand,
        regulatory_notes=regulatory,
        warnings=list(dict.fromkeys(warnings)),
        cost=runtime.budget.snapshot,
        fixture=runtime.fixture,
    )
    # Last ingestion/output guard for identifiers accidentally echoed by a model.
    report = Report.model_validate_json(redact(report.model_dump_json()))
    markdown = render(report)
    repo.save_report(report, markdown)
    directory = runtime.settings.reports_dir / run_id
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "report.md").write_text(markdown, encoding="utf-8")
    (directory / "report.json").write_text(
        json.dumps(report.model_dump(mode="json"), indent=2), encoding="utf-8"
    )
    return {
        "report": report.model_dump(mode="json"),
        "warnings": report.warnings,
        "next_node": "end",
    }
