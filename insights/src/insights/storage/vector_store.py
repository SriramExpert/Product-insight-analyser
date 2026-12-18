from math import sqrt
from typing import Protocol

from sqlalchemy import text

from insights.core.models import Chunk


def cosine(a, b):
    denominator = sqrt(sum(x * x for x in a) * sum(x * x for x in b))
    return sum(x * y for x, y in zip(a, b, strict=True)) / denominator if denominator else 0


class VectorStore(Protocol):
    def search(
        self, run_id: str, vector: list[float], limit: int = 200
    ) -> list[tuple[Chunk, float]]: ...


class PgVectorStore:
    def __init__(self, repo):
        self.repo = repo

    def search(self, run_id, vector, limit=200):
        if len(vector) != 768:
            raise ValueError("Expected 768-dimensional query")
        with self.repo.engine.connect() as conn:
            rows = conn.execute(
                text("""
                SELECT c.id, 1 - (c.embedding <=> CAST(:vector AS vector)) AS score
                FROM chunks c JOIN documents d ON c.document_id = d.id
                WHERE d.run_id = CAST(:run_id AS uuid) AND d.status = 'kept'
                ORDER BY c.embedding <=> CAST(:vector AS vector) LIMIT :limit
            """),
                {"vector": str(vector), "run_id": run_id, "limit": limit},
            ).mappings()
            hits = list(rows)
        return [(self.repo.chunk(run_id, row["id"]), float(row["score"])) for row in hits]


class FixtureVectorStore:
    def __init__(self, repo):
        self.repo = repo

    def search(self, run_id, vector, limit=200):
        return sorted(
            ((c, cosine(c.embedding, vector)) for c in self.repo.chunks(run_id)),
            key=lambda x: x[1],
            reverse=True,
        )[:limit]
