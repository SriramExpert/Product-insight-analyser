from datetime import timezone

from insights.core.models import utcnow

TIER_WEIGHTS = {1: 1.0, 2: 0.8, 3: 0.6, 4: 0.4}


def recency(doc, now=None):
    if not doc.published_at:
        return 0.25
    date = (
        doc.published_at
        if doc.published_at.tzinfo
        else doc.published_at.replace(tzinfo=timezone.utc)
    )
    age = ((now or utcnow()) - date).days
    if age < -1:
        return 0
    return max(0, 1 - max(0, age) / 730)


def confidence(docs, verdict, weights, trends_missing=False, now=None):
    if not docs:
        return 0, "Low"
    # Avoid boosting confidence with multiple pages from one source.
    distinct = {d.domain: d for d in sorted(docs, key=lambda d: d.tier, reverse=True)}
    unique = list(distinct.values())
    components = {
        "source_count": min(len(unique) / 3, 1),
        "tier": sum(TIER_WEIGHTS[d.tier] for d in unique) / len(unique),
        "recency": sum(recency(d, now) for d in unique) / len(unique),
        "entailment": 1 if verdict == "supported" else 0.5 if verdict == "partial" else 0,
        "types": min(len({d.kind for d in docs}) / 3, 1),
    }
    score = sum(weights[k] * v for k, v in components.items())
    if trends_missing:
        score *= 0.9
    score = round(max(0, min(1, score)), 4)
    return score, "High" if score >= 0.75 else "Medium" if score >= 0.5 else "Low"
