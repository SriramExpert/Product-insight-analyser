from insights.core.models import AnalysisOutput, EntailmentOutput, Plan, Synthesis


class FakeGemini:
    """Deterministic offline double. Never constructs a network client."""

    def __init__(self, repo, run_id):
        self.repo, self.run_id = repo, run_id
        self.calls = []

    def generate(self, purpose, payload, schema, tier="fast"):
        self.calls.append(purpose)
        self.repo.log_call(self.run_id, purpose, "fixture-gemini", purpose, 0, 0, 0, True)
        if schema is Plan:
            brief = payload["brief"]
            result = {
                "search_queries": [f"{brief['product']} {brief['target_region']}"],
                "subreddits": brief["subreddits_hint"],
                "news_keywords": [brief["industry"]],
                "trends_terms": [brief["product"]],
                "questions": [brief["goal"]],
            }
        elif schema is AnalysisOutput:
            kind = payload["kind"]
            chunks = payload["chunks"]
            chosen = [c for c in chunks if kind in c["topics"]] or chunks[:1]
            if not chosen:
                result = {"findings": []}
            else:
                # Fixture sentences are deliberately shared across two independent fake domains.
                quote = chosen[0]["text"].split(". ")[0].rstrip(".") + "."
                supports = [c for c in chosen if quote in c["text"]][:2]
                result = {
                    "findings": [
                        {
                            "key": kind,
                            "kind": kind,
                            "title": {
                                "trend": "After-hours demand",
                                "competitor": "Booking positioning",
                                "pain_point": "Missed calls",
                                "opportunity": "After-hours booking opportunity",
                            }[kind],
                            "summary": quote,
                            "citations": [{"chunk_id": c["id"], "quote": quote} for c in supports],
                            "derived_from": [f["key"] for f in payload.get("prior_findings", [])]
                            if kind == "opportunity"
                            else [],
                        }
                    ]
                }
        elif schema is EntailmentOutput:
            result = {
                "verdicts": [{"key": f["key"], "status": "supported"} for f in payload["findings"]]
            }
        elif schema is Synthesis:
            result = {
                "items": [
                    {"text": f["summary"], "finding_keys": [f["key"]]}
                    for f in payload["findings"][:3]
                ]
            }
        else:
            raise ValueError(f"No fixture response for {schema}")
        return schema.model_validate(result)
