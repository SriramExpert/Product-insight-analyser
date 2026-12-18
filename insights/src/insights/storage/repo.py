from uuid import uuid4

from sqlalchemy import and_, select

from insights.core.models import BudgetSnapshot, Chunk, Document, Evidence, Finding, utcnow
from insights.storage import db


class Repository:
    def __init__(self, engine):
        self.engine = engine

    def rows(self, table, *conditions):
        with self.engine.connect() as conn:
            return [dict(row) for row in conn.execute(select(table).where(*conditions)).mappings()]

    def upsert(self, table, values, keys):
        # Native conflict handling also protects concurrent API jobs sharing sources/caches.
        if self.engine.dialect.name == "postgresql":
            from sqlalchemy.dialects.postgresql import insert
        else:
            from sqlalchemy.dialects.sqlite import insert
        stmt = insert(table).values(**values)
        stmt = stmt.on_conflict_do_update(
            index_elements=keys,
            set_={k: getattr(stmt.excluded, k) for k in values if k not in keys and k != "id"},
        )
        with self.engine.begin() as conn:
            return conn.execute(stmt.returning(table.c.id)).scalar_one()

    def new_run(self, brief):
        run_id = str(uuid4())
        with self.engine.begin() as conn:
            conn.execute(
                db.runs.insert().values(
                    id=run_id,
                    brief=brief.model_dump(mode="json"),
                    status="pending",
                    progress="pending",
                    created_at=utcnow(),
                )
            )
        return run_id

    def run(self, run_id):
        rows = self.rows(db.runs, db.runs.c.id == run_id)
        return rows[0] if rows else None

    def update_run(self, run_id, **values):
        with self.engine.begin() as conn:
            conn.execute(db.runs.update().where(db.runs.c.id == run_id).values(**values))

    def save_document(self, doc):
        source_id = self.upsert(
            db.sources,
            {"domain": doc.domain, "tier": doc.tier, "kind": doc.kind},
            ["domain", "kind"],
        )
        values = doc.model_dump(exclude={"id", "domain", "tier", "kind"}) | {"source_id": source_id}
        doc.id = self.upsert(db.documents, values, ["run_id", "url_norm"])
        return doc

    def documents(self, run_id):
        with self.engine.connect() as conn:
            stmt = (
                select(db.documents, db.sources.c.domain, db.sources.c.tier, db.sources.c.kind)
                .join(db.sources, db.documents.c.source_id == db.sources.c.id)
                .where(db.documents.c.run_id == run_id)
            )
            return [Document.model_validate(dict(r)) for r in conn.execute(stmt).mappings()]

    def save_chunk(self, chunk):
        chunk.id = self.upsert(db.chunks, chunk.model_dump(exclude={"id"}), ["document_id", "idx"])
        return chunk

    def chunks(self, run_id):
        with self.engine.connect() as conn:
            stmt = (
                select(db.chunks)
                .join(db.documents, db.chunks.c.document_id == db.documents.c.id)
                .where(db.documents.c.run_id == run_id, db.documents.c.status == "kept")
            )
            return [Chunk.model_validate(dict(r)) for r in conn.execute(stmt).mappings()]

    def chunk(self, run_id, chunk_id):
        with self.engine.connect() as conn:
            stmt = (
                select(db.chunks)
                .join(db.documents, db.chunks.c.document_id == db.documents.c.id)
                .where(and_(db.documents.c.run_id == run_id, db.chunks.c.id == chunk_id))
            )
            row = conn.execute(stmt).mappings().first()
            return Chunk.model_validate(dict(row)) if row else None

    def save_evidence(self, item):
        item.id = self.upsert(
            db.evidence, item.model_dump(exclude={"id"}), ["run_id", "chunk_id", "topic", "quote"]
        )
        return item

    def evidence(self, run_id):
        return [
            Evidence.model_validate(r)
            for r in self.rows(db.evidence, db.evidence.c.run_id == run_id)
        ]

    def save_finding(self, run_id, item):
        item.id = self.upsert(
            db.findings, item.model_dump(exclude={"id"}) | {"run_id": run_id}, ["run_id", "key"]
        )
        return item

    def findings(self, run_id):
        return [
            Finding.model_validate(r)
            for r in self.rows(db.findings, db.findings.c.run_id == run_id)
        ]

    def log_call(self, run_id, node, model, purpose, tokens_in, tokens_out, cost_usd, cached=False):
        with self.engine.begin() as conn:
            conn.execute(
                db.calls.insert().values(
                    run_id=run_id,
                    node=node,
                    model=model,
                    purpose=purpose,
                    tokens_in=tokens_in,
                    tokens_out=tokens_out,
                    cost_usd=cost_usd,
                    cached=cached,
                    created_at=utcnow(),
                )
            )
            # Ledger and aggregate update commit together; retries/resume cannot reset spending.
            conn.execute(
                db.runs.update()
                .where(db.runs.c.id == run_id)
                .values(
                    token_in=db.runs.c.token_in + tokens_in,
                    token_out=db.runs.c.token_out + tokens_out,
                    cost_usd=db.runs.c.cost_usd + cost_usd,
                )
            )

    def cost(self, run_id):
        row = self.run(run_id)
        return BudgetSnapshot(
            tokens_in=row["token_in"], tokens_out=row["token_out"], cost_usd=row["cost_usd"]
        )

    def call_log(self, run_id):
        return self.rows(db.calls, db.calls.c.run_id == run_id)

    def save_report(self, report, markdown):
        self.upsert(
            db.reports,
            {
                "run_id": report.run_id,
                "json": report.model_dump(mode="json"),
                "markdown": markdown,
                "created_at": utcnow(),
            },
            ["run_id"],
        )

    def report(self, run_id):
        rows = self.rows(db.reports, db.reports.c.run_id == run_id)
        return rows[0] if rows else None
