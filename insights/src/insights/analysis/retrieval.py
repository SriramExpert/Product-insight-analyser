from collections import Counter

from insights.analysis.confidence import TIER_WEIGHTS, recency
from insights.storage.vector_store import cosine


def retrieve(store, repo, embeddings, run_id, query, max_docs=50, max_chunks=20):
    vector = embeddings.embed([query], task="RETRIEVAL_QUERY")[0]
    candidates = store.search(run_id, vector, 200)
    docs = {d.id: d for d in repo.documents(run_id)}
    scores = {}
    for chunk, score in candidates:
        doc = docs[chunk.document_id]
        weighted = max(0, score) * TIER_WEIGHTS[doc.tier] * (0.25 + 0.75 * recency(doc))
        scores[doc.id] = max(scores.get(doc.id, 0), weighted)
    best_docs = set(sorted(scores, key=scores.get, reverse=True)[:max_docs])
    candidates = [(c, score) for c, score in candidates if c.document_id in best_docs]
    selected, per_doc = [], Counter()
    while candidates and len(selected) < max_chunks:
        eligible = [(c, score) for c, score in candidates if per_doc[c.document_id] < 3]
        if not eligible:
            break

        def mmr(pair):
            c, score = pair
            similarity = max((cosine(c.embedding, s.embedding) for s in selected), default=0)
            return 0.7 * score - 0.3 * similarity

        best, _ = max(eligible, key=mmr)
        selected.append(best)
        per_doc[best.document_id] += 1
        candidates = [(c, score) for c, score in candidates if c.id != best.id]
    return selected
