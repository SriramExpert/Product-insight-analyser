from datetime import datetime, timezone

from insights.analysis.confidence import confidence
from insights.analysis.trend_math import growth, mention_growth, slope, summarize
from insights.collectors.web import extract
from insights.core.models import Document, RawDocument
from insights.core.settings import ROOT
from insights.graph.verification_node import match_quote, numbers_supported
from insights.processing.chunk import chunk_document
from insights.processing.clean import clean, english
from insights.processing.dedupe import Deduper, normalize_url
from insights.processing.filter import keep
from insights.processing.verify_source import verify_source


def test_url_normalization_and_dedupe():
    assert (
        normalize_url("HTTPS://www.Example.com/path/?utm_source=x&b=2&a=1#frag")
        == "https://example.com/path?a=1&b=2"
    )
    deduper = Deduper()
    text = "The dental clinic needs appointment booking and a receptionist. " * 10
    assert not deduper.duplicate("https://a.example/page", text)
    assert deduper.duplicate("https://b.example/page", text)
    assert deduper.duplicate("https://c.example/page", text + "Updated.")


def test_clean_language_extract():
    result = clean("Email me test@example.org or 212-555-0199, @someone and u/user.")
    assert "test@example" not in result and "212-555" not in result and "@someone" not in result
    assert english("The dental clinic is open for booking.")
    assert not english("La clinique est ouverte", "fr")
    doc = extract((ROOT / "tests/fixtures/page.html").read_text(), "https://example.org")
    assert doc.published_at.year == 2026
    assert doc.meta["organization"] == "Example organization"
    assert "example.org" not in doc.content


def test_filter_and_tiers():
    doc = RawDocument(
        url="http://cdc.gov/report",
        title="Dental",
        content="The dental clinic is evaluating appointment booking. " * 10,
        published_at=datetime(2020, 1, 1, tzinfo=timezone.utc),
    )
    assert not keep(doc, ["dental"], 100, 24)[0]
    doc.kind = "patent"
    assert keep(doc, ["dental"], 100, 24)[0]
    domain, tier, flags = verify_source(doc, {})
    assert domain == "cdc.gov" and tier == 1 and "http_only" in flags


def test_chunk_size_and_overlap():
    doc = Document(
        run_id="test",
        domain="example.org",
        tier=3,
        url_norm="https://example.org",
        content_hash="x",
        url="https://example.org",
        title="Test",
        content="The dental clinic needs a reliable appointment booking process. " * 100,
    )
    chunks = chunk_document(doc)
    assert len(chunks) > 2 and all(c.token_count <= 320 for c in chunks)
    assert (
        chunks[0].text.split()[-5:] == chunks[1].text.split()[len(chunks[1].text.split()[:0]) : 5]
        or chunks[0].text[-30:] in chunks[1].text
    )
    assert len({c.idx for c in chunks}) == len(chunks)


def test_numeric_trends():
    assert slope([1, 2, 3]) == 1
    assert growth(0, 5) is None
    assert mention_growth(10, 15)["growth_percent"] == 50
    result = summarize(["2025-01-01", "2026-01-01"], [20, 40])
    assert result["yoy_percent"] == 100
    assert summarize(["2026-01-01"], [20])["slope_per_day"] is None


def test_quote_and_number_verification():
    assert match_quote("The clinic uses booking.", "The clinic uses booking. More text.")
    assert (
        match_quote("The clinic  uses booking.", "The clinic uses booking.")
        == "The clinic uses booking."
    )
    assert match_quote("A completely fabricated quotation", "The clinic uses booking.") is None
    assert numbers_supported("Price $1,000", "Price $1000")
    assert not numbers_supported("Price $500", "Price $1000")
    assert not numbers_supported("Growth 50%", "50 customers")
    assert not numbers_supported("Growth -50%", "Growth 50%")
    assert not numbers_supported("Dated 2026-12-13", "Dated 2026-01-13; count 12")
    assert not numbers_supported("Market 5 billion", "Market 5 million")


def test_confidence_formula(settings):
    now = datetime(2026, 6, 1, tzinfo=timezone.utc)
    docs = [
        Document(
            run_id="test",
            domain=f"{i}.org",
            tier=1,
            url_norm=f"https://{i}.org",
            content_hash=str(i),
            url=f"https://{i}.org",
            title="Test",
            content="Test",
            kind=kind,
            published_at=now,
        )
        for i, kind in enumerate(["web", "rss", "gov"])
    ]
    assert confidence(docs, "supported", settings.confidence_weights, now=now) == (1, "High")
    assert confidence(docs, "partial", settings.confidence_weights, now=now)[0] == 0.925
    assert confidence([], "supported", settings.confidence_weights) == (0, "Low")
