from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    Float,
    Integer,
    MetaData,
    String,
    Table,
    UniqueConstraint,
    create_engine,
)
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.types import UserDefinedType

from insights.core.settings import ROOT


class Vector(UserDefinedType):
    cache_ok = True

    def get_col_spec(self, **kwargs):
        return "VECTOR(768)"

    def bind_processor(self, dialect):
        return lambda value: str(value) if value is not None else None

    def result_processor(self, dialect, coltype):
        import json

        return lambda value: json.loads(value) if isinstance(value, str) else value


metadata = MetaData()
uid = String().with_variant(UUID(as_uuid=False), "postgresql")
runs = Table(
    "research_runs",
    metadata,
    Column("id", uid, primary_key=True),
    Column("brief", JSON),
    Column("status", String),
    Column("created_at", DateTime(timezone=True)),
    Column("finished_at", DateTime(timezone=True)),
    Column("token_in", Integer, default=0),
    Column("token_out", Integer, default=0),
    Column("cost_usd", Float, default=0),
    Column("error", String),
    Column("progress", String),
    Column("state", JSON),
)
sources = Table(
    "sources",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("domain", String),
    Column("tier", Integer),
    Column("kind", String),
    UniqueConstraint("domain", "kind"),
)
documents = Table(
    "documents",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("run_id", uid),
    Column("source_id", Integer),
    Column("url", String),
    Column("url_norm", String),
    Column("title", String),
    Column("author", String),
    Column("published_at", DateTime(timezone=True)),
    Column("fetched_at", DateTime(timezone=True)),
    Column("content", String),
    Column("content_hash", String),
    Column("lang", String),
    Column("meta", JSON),
    Column("relevance_score", Float),
    Column("status", String),
    UniqueConstraint("run_id", "url_norm"),
)
chunks = Table(
    "chunks",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("document_id", Integer),
    Column("idx", Integer),
    Column("text", String),
    Column("token_count", Integer),
    Column("embedding", JSON().with_variant(Vector(), "postgresql")),
    UniqueConstraint("document_id", "idx"),
)
evidence = Table(
    "evidence",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("run_id", uid),
    Column("chunk_id", Integer),
    Column("document_id", Integer),
    Column("quote", String),
    Column("topic", String),
    Column("stance", String),
    Column("created_at", DateTime(timezone=True)),
    UniqueConstraint("run_id", "chunk_id", "topic", "quote"),
)
findings = Table(
    "findings",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("run_id", uid),
    Column("key", String),
    Column("kind", String),
    Column("title", String),
    Column("summary", String),
    Column("evidence_ids", JSON().with_variant(ARRAY(Integer), "postgresql")),
    Column("derived_from", JSON),
    Column("risks", String),
    Column("confidence_score", Float),
    Column("confidence_label", String),
    Column("verified", Boolean),
    Column("notes", String),
    UniqueConstraint("run_id", "key"),
)
calls = Table(
    "llm_calls",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("run_id", uid),
    Column("node", String),
    Column("model", String),
    Column("purpose", String),
    Column("tokens_in", Integer),
    Column("tokens_out", Integer),
    Column("cost_usd", Float),
    Column("cached", Boolean),
    Column("created_at", DateTime(timezone=True)),
)
reports = Table(
    "reports",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("run_id", uid, unique=True),
    Column("markdown", String),
    Column("json", JSON),
    Column("created_at", DateTime(timezone=True)),
)


def make_engine(url):
    return create_engine(
        url, connect_args={"check_same_thread": False} if url.startswith("sqlite") else {}
    )


def initialize(engine):
    if engine.dialect.name == "postgresql":
        with engine.begin() as conn:
            for statement in (ROOT / "migrations/001_init.sql").read_text().split(";"):
                if statement.strip():
                    conn.exec_driver_sql(statement)
    else:
        metadata.create_all(engine)
