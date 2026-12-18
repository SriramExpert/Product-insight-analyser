import re
from html import unescape


def redact(text):
    text = re.sub(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", "[email redacted]", text)
    text = re.sub(
        r"(?<!\w)(?:\+\d{1,3}[ .-]?)?(?:\(\d{3}\)|\d{3})[ .-]\d{3}[ .-]\d{4}(?!\w)",
        "[phone redacted]",
        text,
    )
    text = re.sub(r"(?<!\w)(?:u/|@)[\w-]+", "[username redacted]", text)
    return text


def clean(text):
    return re.sub(r"\s+", " ", redact(unescape(text))).strip()


def english(text, declared="en"):
    if declared and declared.lower().split("-")[0] != "en":
        return False
    letters = [c for c in text if c.isalpha()]
    if not letters or sum(c.isascii() for c in letters) / len(letters) < 0.9:
        return False
    words = set(re.findall(r"[a-z]+", text.lower()))
    # Conservative deterministic heuristic, deliberately not a probabilistic language model.
    return bool(words & {"the", "and", "for", "with", "of", "to", "in", "is", "are", "that"})
