from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field, field_validator


def utcnow():
    return datetime.now(timezone.utc)


class BudgetLimits(BaseModel):
    max_usd: float = Field(default=1, gt=0)
    max_docs: int = Field(default=400, ge=1, le=10000)


class Brief(BaseModel):
    name: str = "research"
    product: str = Field(min_length=3, max_length=500)
    industry: str = Field(min_length=2, max_length=200)
    target_region: str = Field(min_length=2, max_length=100)
    goal: str = Field(min_length=5, max_length=1000)
    competitor_seeds: list[str] = Field(default_factory=list, max_length=20)
    subreddits_hint: list[str] = Field(default_factory=list, max_length=6)
    public_data_urls: list[str] = Field(default_factory=list, max_length=30)
    max_age_months: int = Field(default=24, ge=1, le=120)
    budget: BudgetLimits = Field(default_factory=BudgetLimits)

    @field_validator("product", "industry", "target_region", "goal")
    @classmethod
    def not_vague(cls, value):
        value = value.strip()
        if len(value) < 2 or value.lower() in {"anything", "unknown", "tbd", "all", "?"}:
            raise ValueError("Specify a concrete product, industry, target region and goal")
        return value


class Plan(BaseModel):
    search_queries: list[str] = Field(max_length=15)
    subreddits: list[str] = Field(default_factory=list, max_length=6)
    news_keywords: list[str] = Field(default_factory=list, max_length=15)
    competitor_names: list[str] = Field(default_factory=list, max_length=15)
    patent_keywords: list[str] = Field(default_factory=list, max_length=10)
    patent_cpc: list[str] = Field(default_factory=list, max_length=10)
    trends_terms: list[str] = Field(default_factory=list, max_length=5)
    public_data_hints: list[str] = Field(default_factory=list, max_length=10)
    questions: list[str] = Field(default_factory=list, max_length=8)


class RawDocument(BaseModel):
    url: str
    title: str
    content: str
    kind: Literal["web", "rss", "reddit", "trends", "patent", "gov"] = "web"
    author: str | None = None
    published_at: datetime | None = None
    fetched_at: datetime = Field(default_factory=utcnow)
    lang: str = "en"
    meta: dict = Field(default_factory=dict)


class Document(RawDocument):
    id: int = 0
    run_id: str
    domain: str
    tier: int = Field(ge=1, le=4)
    url_norm: str
    content_hash: str
    relevance_score: float = 0
    status: Literal["kept", "filtered", "duplicate"] = "kept"


class Chunk(BaseModel):
    id: int = 0
    document_id: int
    idx: int
    text: str
    token_count: int
    embedding: list[float] = Field(default_factory=list)


class CitationDraft(BaseModel):
    chunk_id: int
    quote: str = Field(min_length=12, max_length=2000)


class FindingDraft(BaseModel):
    key: str
    kind: Literal["trend", "competitor", "pain_point", "opportunity"]
    title: str
    summary: str
    citations: list[CitationDraft] = Field(min_length=1, max_length=10)
    derived_from: list[str] = Field(default_factory=list)
    risks: str = ""


class AnalysisOutput(BaseModel):
    findings: list[FindingDraft] = Field(default_factory=list, max_length=8)


class Evidence(BaseModel):
    id: int = 0
    run_id: str
    chunk_id: int
    document_id: int
    quote: str
    topic: str
    stance: str = "supporting"
    created_at: datetime = Field(default_factory=utcnow)


class Finding(BaseModel):
    id: int = 0
    key: str
    kind: str
    title: str
    summary: str
    evidence_ids: list[int]
    derived_from: list[str] = Field(default_factory=list)
    risks: str = ""
    confidence_score: float = 0
    confidence_label: str = "Low"
    verified: bool = False
    notes: str = ""


class Verdict(BaseModel):
    key: str
    status: Literal["supported", "partial", "unsupported"]
    note: str = ""


class EntailmentOutput(BaseModel):
    verdicts: list[Verdict]


class SummaryItem(BaseModel):
    text: str
    finding_keys: list[str] = Field(min_length=1)


class Synthesis(BaseModel):
    items: list[SummaryItem] = Field(default_factory=list, max_length=3)


class BudgetSnapshot(BaseModel):
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0
    exhausted: bool = False


class Report(BaseModel):
    run_id: str
    brief: Brief
    executive_summary: list[dict]
    findings: list[Finding]
    evidence: list[dict]
    demand_signals: list[dict]
    regulatory_notes: list[dict] = Field(default_factory=list)
    warnings: list[str]
    cost: BudgetSnapshot
    fixture: bool = False
    method: str = "Clean, deduplicate, filter, embed, retrieve, analyze, verify; confidence computed from cited sources."
