import re

from insights.core.models import Chunk


def token_estimate(text):
    return max(1, (len(text.encode()) + 3) // 4)


def chunk_document(doc, target=320, overlap=40):
    words = re.findall(r"\S+", doc.content)
    result, start = [], 0
    while start < len(words):
        end = start
        while end < len(words) and token_estimate(" ".join(words[start : end + 1])) <= target:
            end += 1
        if end == start:
            # Bound unusually long tokens (e.g. encoded payloads), never exceed context caps.
            end += 1
        text = " ".join(words[start:end])[: target * 4]
        result.append(
            Chunk(document_id=doc.id, idx=len(result), text=text, token_count=token_estimate(text))
        )
        if end == len(words):
            break
        next_start = end
        while (
            next_start > start + 1
            and token_estimate(" ".join(words[next_start - 1 : end])) <= overlap
        ):
            next_start -= 1
        start = max(start + 1, next_start)
    return result
