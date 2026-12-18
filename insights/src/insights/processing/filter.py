import re
from datetime import timedelta, timezone

from insights.core.models import utcnow
from insights.processing.clean import english


def relevance(text, keywords):
    ignored = {"the", "and", "for", "with", "from", "this", "that", "find", "identify"}
    terms = set(re.findall(r"[a-z]{3,}", " ".join(keywords).lower())) - ignored
    words = set(re.findall(r"[a-z]{3,}", text.lower()))
    return len(words & terms) / max(1, len(terms))


def keep(doc, keywords, min_chars, max_age_months, now=None):
    score = relevance(doc.title + " " + doc.content, keywords)
    if len(doc.content) < min_chars or not english(doc.content, doc.lang) or score == 0:
        return False, score
    if doc.published_at and doc.kind != "patent" and not doc.meta.get("is_report"):
        date = (
            doc.published_at.replace(tzinfo=timezone.utc)
            if doc.published_at.tzinfo is None
            else doc.published_at
        )
        now = now or utcnow()
        if date < now - timedelta(days=max_age_months * 30.4375) or date > now + timedelta(days=1):
            return False, score
    return True, score
