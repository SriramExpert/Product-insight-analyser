# INSIGHTS: Product Trend & Opportunity Research Engine

> Single source of truth for codex. Read fully before writing any code.
> Target: foreign (non-India) B2B clients. Cloud/LLM: Google Vertex AI (Gemini) only.

---

## 1. Purpose

Given a **research brief** (product / industry / market / goal), produce an **evidence-backed report** covering:
emerging trends, competitors, customer pain points, demand signals, opportunity areas, supporting evidence, confidence, sources.

**MVP brief (reference use case):**
> "Find emerging AI receptionist opportunities for dental clinics in the US."

The system must stay generic: the vertical, region and sources come from the brief, not from hardcoded logic.

**Client problem it solves:** clients pay for *decisions*, not data dumps. Every claim in the report must be traceable to a source and carry a confidence label. No claim without evidence.

### Target clients / market assumptions
- Foreign clients: US first, then UK, CA, AU, EU. English-language sources only in MVP.
- Region is a brief parameter (`target_region`) used in search queries, Trends geo, and regulatory notes.
- Currency / units are reported as found in the source; never converted silently.

---

## 2. Architecture review: what changed vs. the original diagram

| # | Original | Decision | Why |
|---|----------|----------|-----|
| 1 | 6 separate LLM "agents" chained | **3 LangGraph nodes** (Research, Analysis, Verification) sharing one state | Each extra agent re-reads context = repeated token cost. Fewer, controlled Gemini calls. |
| 2 | Send scraped data to LLM | **Funnel**: clean → dedupe → rule filter → embedding retrieval → top 50 docs → top 20 chunks → Gemini | Gemini sees ~1% of raw data. This is the main cost saver. |
| 3 | PostgreSQL + Qdrant | **PostgreSQL + pgvector** for MVP; keep a `VectorStore` interface so Qdrant can be swapped in later | One database to run/back up/pay for. Qdrant only needed at large scale. |
| 4 | Playwright + BS4 for all web | **httpx + trafilatura by default**, Playwright only for JS-only pages | Playwright is slow and heavy; most pages don't need it. |
| 5 | Trend detection by LLM | **Numeric trends computed in code** (Trends slope, YoY, mention growth); LLM only interprets | Cheaper and more reliable than asking an LLM to eyeball numbers. |
| 6 | "Fact checker agent" | **Verification node = deterministic checks first, one LLM entailment pass second** | Most hallucinations are catchable with string/ID checks for free. |
| 7 | Confidence output | **Confidence computed by formula** (source count, diversity, recency, tier), not self-reported by the LLM | LLM-declared confidence is unreliable. |
| 8 | Streamlit + PDF + API | MVP = **CLI + FastAPI + Markdown/JSON report**. Streamlit and PDF are Phase 2. | Avoid unwanted scope. |
| 9 | (missing) | Added: **budget guard, LLM call log, caching, resumable runs, compliance rules, evaluation** | Needed for cost control and production trust. |

**Verdict:** the original flow (plan → collect → process → store → retrieve → analyze → verify → report) is correct. The changes above are about cost, reliability, and scope.

---

## 3. Design principles

1. **LLM last, code first.** Anything doable with rules, SQL, regex, math or embeddings is done without Gemini.
2. **Evidence-first.** Every finding references evidence IDs (`E123`). Findings without valid evidence are dropped.
3. **Budget guard.** Every run has a hard cap (tokens and USD). The graph stops gracefully when reached and reports partial results.
4. **Idempotent and resumable.** Re-running a brief reuses cached fetches/embeddings. LangGraph checkpoints let a failed run resume.
5. **Structured outputs only.** Gemini is always called with a JSON schema (Pydantic). No free-text parsing.
6. **Small and boring.** No feature outside this spec.

---

## 4. Final architecture

```
                      RESEARCH BRIEF (CLI / API)
              product · industry · region · goal · budget
                               │
                               ▼
                     ┌──────────────────┐
                     │ PLAN (1 Gemini   │  queries, subreddits, keywords,
                     │  Flash call)     │  competitor seeds, patent terms
                     └────────┬─────────┘
                               ▼
   ┌───────────────────── LangGraph (shared ResearchState) ─────────────────────┐
   │                                                                             │
   │  RESEARCH NODE (no LLM)                                                     │
   │   collectors: web · rss/news · reddit · trends · patents · public data      │
   │   → clean → dedupe → rule filter → chunk → embed (Vertex embeddings)        │
   │   → store (PostgreSQL + pgvector)                                           │
   │                    │                                                        │
   │                    ▼                                                        │
   │  ANALYSIS NODE (few Gemini calls)                                           │
   │   retrieve top 50 docs → top 20 chunks per topic                            │
   │   trends (numeric + LLM interpret) · competitors · pain points ·            │
   │   opportunities                                                             │
   │                    │                                                        │
   │                    ▼                                                        │
   │  VERIFICATION NODE                                                          │
   │   deterministic checks → 1 LLM entailment pass → confidence formula         │
   │                    │                                                        │
   │        insufficient evidence? ──yes (max 1 loop)──► back to RESEARCH        │
   └────────────────────┬────────────────────────────────────────────────────────┘
                        ▼
              REPORT (1 Gemini synthesis call)
                        ▼
             report.md  ·  report.json  ·  FastAPI
```

---

## 5. Tech stack (fixed; do not add libraries outside this list without asking)

| Area | Choice |
|------|--------|
| Language | Python 3.11+, managed with `uv` (or venv + pip), all inside `insights/` |
| Orchestration | `langgraph` (+ Postgres checkpointer) |
| LLM + embeddings | `google-genai` SDK with `vertexai=True` (Vertex AI only). No other LLM provider. |
| Web fetch | `httpx`, `trafilatura` (main-text extraction), `selectolax` or `beautifulsoup4` (fallback) |
| Dynamic pages | `playwright` (optional extra, off by default) |
| RSS | `feedparser` |
| Reddit | `praw` (official API, read-only) |
| Trends | Google Trends via an adapter (see §8.4) |
| Patents | BigQuery public dataset via `google-cloud-bigquery` |
| DB | PostgreSQL 16 + `pgvector`, `psycopg[binary]` + `sqlalchemy` |
| Schemas | `pydantic` v2, `pydantic-settings` |
| API / CLI | `fastapi`, `uvicorn`, `typer` |
| Report | `jinja2` |
| Quality | `pytest`, `ruff`, `respx` or `vcrpy` (recorded HTTP fixtures) |
| Local infra | `docker-compose.yml` with **postgres+pgvector only** |

---

## 6. Folder structure

```
insights/
├── PROJECT_SPEC.md
├── codex.md
├── README.md
├── pyproject.toml
├── .env.example            # never commit real .env
├── .gitignore              # .env, .venv, data/, *.pyc, reports/
├── docker-compose.yml
├── config/
│   ├── settings.yaml       # budgets, model names, thresholds
│   ├── source_tiers.yaml   # domain → tier (1 gov/research, 2 trade press, 3 blogs, 4 forums)
│   └── briefs/
│       └── dental_ai_receptionist_us.yaml
├── migrations/
│   └── 001_init.sql
├── src/insights/
│   ├── __init__.py
│   ├── cli.py
│   ├── api/main.py
│   ├── core/
│   │   ├── settings.py
│   │   ├── budget.py        # token/USD guard + pricing table
│   │   ├── logging.py
│   │   └── models.py        # Pydantic schemas (brief, evidence, findings)
│   ├── llm/
│   │   ├── client.py        # Vertex Gemini wrapper: retries, schema output, cost log
│   │   ├── embeddings.py    # batched Vertex embeddings + cache
│   │   └── prompts/         # *.md prompt templates, versioned
│   ├── collectors/
│   │   ├── base.py          # Collector interface, rate limit, robots.txt, cache
│   │   ├── web.py
│   │   ├── rss_news.py
│   │   ├── reddit.py
│   │   ├── trends.py
│   │   ├── patents.py
│   │   └── public_data.py
│   ├── processing/
│   │   ├── clean.py         # boilerplate, language detect, PII redaction
│   │   ├── dedupe.py        # URL normalize + hash + simhash/minhash
│   │   ├── filter.py        # keyword/rule filter, recency, min length
│   │   ├── chunk.py
│   │   └── verify_source.py # domain tier, https, date present, author/org
│   ├── storage/
│   │   ├── db.py
│   │   ├── repo.py
│   │   └── vector_store.py  # interface + PgVectorStore (Qdrant later)
│   ├── graph/
│   │   ├── state.py
│   │   ├── planner.py
│   │   ├── research_node.py
│   │   ├── analysis_node.py
│   │   ├── verification_node.py
│   │   └── build.py         # LangGraph assembly + checkpointer
│   ├── analysis/
│   │   ├── trend_math.py    # slope, YoY, mention growth (no LLM)
│   │   ├── retrieval.py     # top docs → top chunks, MMR diversity
│   │   └── confidence.py    # scoring formula
│   └── report/
│       ├── render.py
│       └── templates/report.md.j2
├── tests/
│   ├── fixtures/            # saved HTML/RSS/JSON samples
│   └── ...
└── data/                    # local cache, gitignored
```

---

## 7. Data model (PostgreSQL)

```sql
CREATE EXTENSION IF NOT EXISTS vector;

research_runs(id uuid pk, brief jsonb, status text, created_at, finished_at,
              token_in bigint, token_out bigint, cost_usd numeric, error text)

sources(id serial pk, domain text, tier smallint, kind text)      -- web|rss|reddit|trends|patent|gov

documents(id serial pk, run_id uuid, source_id int, url text, url_norm text unique-per-run,
          title text, author text, published_at timestamptz, fetched_at timestamptz,
          content text, content_hash text, lang text, meta jsonb,
          relevance_score real, status text)                      -- kept|filtered|duplicate

chunks(id serial pk, document_id int, idx int, text text, token_count int,
       embedding vector(768))                                     -- dim MUST match embedding model
-- index: hnsw (embedding vector_cosine_ops)

evidence(id serial pk, run_id uuid, chunk_id int, document_id int,
         quote text, topic text, stance text, created_at)         -- referenced as E{id} in reports

findings(id serial pk, run_id uuid, kind text,                    -- trend|competitor|pain_point|opportunity
         title text, summary text, evidence_ids int[],
         confidence_score real, confidence_label text, verified bool, notes text)

llm_calls(id serial pk, run_id uuid, node text, model text, purpose text,
          tokens_in int, tokens_out int, cost_usd numeric, cached bool, created_at)

reports(id serial pk, run_id uuid, markdown text, json jsonb, created_at)
```

Rules: `documents` deduped on `url_norm` + `content_hash`. Raw HTML is cached on disk in `data/cache/`, not in DB.

---

## 8. Pipeline stages in detail

### 8.1 Plan (1 Gemini Flash call)
Input: brief. Output (Pydantic): search queries (max 15), subreddits (max 6), news keywords, competitor name guesses, patent CPC/keywords, Trends terms (max 5), public-data hints, "must-answer questions" (max 8).
Guard: if the brief is too vague, fail with a clear message asking for product + region + goal. Do not guess.

### 8.2 Collect (no LLM)
All collectors implement `collect(plan, limits) -> list[RawDocument]`, are independent, run concurrently with per-domain rate limits, and write a raw cache.

Global rules for every collector:
- Check `robots.txt`; skip disallowed paths.
- Identify with a clear User-Agent; 1–2 req/sec/domain max; exponential backoff on 429/5xx.
- Hard caps: `max_docs_per_source`, `max_total_docs` (defaults in `settings.yaml`).
- No login-walled, paywalled, or CAPTCHA-protected scraping. Skip and log.
- No personal data collection. Redact emails, phone numbers, usernames.

### 8.3 Source-by-source

| Source | Method | Notes |
|--------|--------|-------|
| Web / competitors | Search-result URLs (from RSS/News + seed competitor domains), fetch with httpx, extract with trafilatura | Competitor pages worth extracting: home, pricing, features, blog. Playwright only if extracted text < threshold. |
| News / RSS | `feedparser` on Google News RSS queries + trade-press feeds listed in config | Free, stable, dated. |
| Reddit | Official API via PRAW, read-only, top/recent posts + top comments of planned subreddits | Requires API credentials; check Reddit's current API terms for commercial use before production. Store no usernames. |
| Google Trends | Adapter interface `TrendsProvider`. Implementations: `PytrendsProvider` (unofficial, fragile) and `OfficialTrendsProvider` (if access exists). | Cache aggressively (24h+), limit terms, degrade gracefully: if Trends fails, continue and lower confidence, do not crash. Verify current API status before building. |
| Patents | BigQuery `patents-public-data.patents.publications` | **Always dry-run first and cap bytes scanned** (`maximum_bytes_billed`). Filter by date and CPC, select only needed columns. Do not scrape Google Patents pages. |
| Public data | Configurable list of URLs/CSV/JSON (industry associations, government stats, public reports) | Start with a small curated list per vertical in the brief file. |

### 8.4 Process (no LLM)
1. **Clean:** strip boilerplate, normalize whitespace, language detect (keep English), redact PII.
2. **Deduplicate:** normalize URL (strip UTM etc.), exact `content_hash`, near-duplicate via simhash/minhash.
3. **Filter:** drop docs shorter than N chars, older than `max_age_months` (except patents/reports), or failing keyword/rule relevance (score from keyword overlap with plan). Keep `relevance_score`.
4. **Source verification:** assign tier from `source_tiers.yaml`; flag missing date, missing author/org, http-only, unknown domain.
5. **Chunk:** 250–400 tokens with small overlap; keep title + URL in metadata.
6. **Embed:** Vertex embedding model in batches; skip chunks whose `content_hash` was already embedded. Only embed docs that survived the filter.
7. **Store** in PostgreSQL/pgvector.

### 8.5 Retrieve (no LLM)
Per analysis topic (trends, competitors, pain points, opportunities):
1. Vector search top ~200 chunks with a topic query embedding.
2. Aggregate to documents, keep **top 50 docs** (score × source tier × recency).
3. Choose **top 20 chunks** using MMR (diversity) with max 3 chunks per document.
4. These 20 chunks (plus numeric trend summaries) are the only text Gemini sees for that topic.

### 8.6 Analysis node (Gemini)
Four focused calls, each with a JSON schema, each returning findings **with evidence chunk IDs and a verbatim supporting quote**:
- **Trends:** numeric trend stats from `trend_math.py` + chunks → interpretation of emerging trends.
- **Competitors:** name, positioning, pricing signals, strengths/gaps, evidence.
- **Pain points:** recurring complaints/needs from Reddit/forums/reviews, with frequency hints.
- **Opportunities:** derived from the three above; each must reference at least one trend/pain-point/competitor gap finding.

Use Flash for extraction-style calls; Pro only for the opportunities call and final synthesis if quality requires it (configurable).

### 8.7 Verification node
Deterministic checks (free):
1. Every `evidence_id` exists in the DB.
2. Supporting `quote` is found in the referenced chunk (exact, else fuzzy ≥ 0.9).
3. Every finding has ≥ 1 evidence; opportunities have ≥ 2 independent sources (different domains).
4. Numbers/dates in the summary appear in evidence.
5. Source-tier and recency check.

Then **one LLM entailment pass** (Flash): "Does this evidence support this claim? supported / partial / unsupported", batched across all findings in one call.

Outcome: unsupported → dropped; partial → kept with note and lowered score. If fewer than `min_verified_findings` remain and `loops < 1`, route back to Research once with gap-focused queries; otherwise finish with a "limited evidence" warning.

### 8.8 Confidence formula (in `confidence.py`)
```
score = 0.30 * source_count_norm      # distinct domains supporting
      + 0.25 * tier_quality           # avg tier weight (tier1=1.0 … tier4=0.4)
      + 0.20 * recency_norm
      + 0.15 * llm_entailment         # supported=1, partial=0.5
      + 0.10 * cross_source_type      # web + reddit + news etc.
High ≥ 0.75 · Medium 0.5–0.75 · Low < 0.5
```
Weights live in `settings.yaml` and can be tuned.

### 8.9 Report (1 Gemini call + template)
Gemini writes only the executive summary and prose connectors from *already verified* findings. Tables, source lists, and confidence values come from code/template.

Sections:
1. Executive summary (what to do, top 3 opportunities)
2. Emerging trends
3. Competitor landscape (table)
4. Customer pain points
5. Market / demand signals (Trends numbers, patent activity, news volume)
6. Opportunity areas (ranked; each with why-now, evidence, confidence, risks)
7. Regulatory / market considerations for the target region (only if supported by evidence; not legal advice)
8. Evidence appendix (`E#` → quote → URL → date → tier)
9. Method, limitations, and run cost

Output: `report.md` and `report.json` (same content, machine-readable).

---

## 9. Vertex AI / Gemini usage

- SDK: `google-genai` with `vertexai=True`, `project`, `location` from env. Auth: Application Default Credentials (service account with least privilege: Vertex AI User, BigQuery Job User). **No API keys from AI Studio.**
- Model IDs are **configuration, not code**:
  - `GEMINI_MODEL_LITE` (cheap triage/planning)
  - `GEMINI_MODEL_FAST` (extraction, verification)
  - `GEMINI_MODEL_PRO` (final synthesis / opportunities, optional)
  - Defaults can be Gemini Flash-Lite / Flash / Pro family names; **check Vertex Model Garden for currently available IDs and pricing before first run.**
- Embeddings: Vertex text embedding model (English) with output dimension matching the pgvector column (default 768). Store model name + dim in settings; changing it requires re-embedding.
- Always: `response_mime_type=application/json` + `response_schema`, `temperature 0–0.2`, `max_output_tokens` set per call.
- Retries with backoff; on schema failure retry once with the error message, then fail that step (don't loop).
- **Cost levers:** context caching for repeated system/instruction blocks if supported and worthwhile; Vertex batch prediction for non-urgent large jobs; embeddings cached by content hash; LLM response cache keyed by hash(prompt + model) in dev.
- Every call is logged to `llm_calls` with token counts and computed USD (pricing table in `settings.yaml`, easy to update).

### Expected Gemini call inventory per run (target)
| Call | Model tier | Count |
|------|-----------|-------|
| Planner | Lite/Fast | 1 |
| Trends / Competitors / Pain points | Fast | 3 |
| Opportunities | Fast or Pro | 1 |
| Entailment verification | Fast | 1–2 |
| Final summary | Fast or Pro | 1 |
| **Total** | | **~7–9 calls** |

Target: ≤ ~200K input tokens and a few tens of cents to low single-digit dollars per run depending on model choice. Measure, then tune. The budget guard enforces `max_usd_per_run` (default low, e.g. 1.00) and aborts further LLM calls when hit.

---

## 10. LangGraph design

```python
class ResearchState(TypedDict):
    run_id: str
    brief: Brief
    plan: Plan | None
    doc_ids: list[int]
    findings: list[Finding]
    verified: list[Finding]
    loops: int
    budget: BudgetSnapshot
    warnings: list[str]
    report: Report | None
```

Nodes: `plan → research → analysis → verification → (research | report) → END`.
- Conditional edge after verification: gaps and `loops < max_loops (1)` → `research` else `report`.
- Checkpointer: Postgres saver so a crashed run resumes.
- Nodes are thin; logic lives in the modules under `collectors/`, `processing/`, `analysis/`.

---

## 11. Interfaces

**CLI**
```
insights db init
insights run --brief config/briefs/dental_ai_receptionist_us.yaml [--dry-run] [--max-usd 1.0]
insights report --run-id <id> --format md|json
insights cost --run-id <id>
```
`--dry-run` executes plan + collection limits + prints estimated tokens/cost **without calling Gemini beyond the planner** (or with a stubbed planner).

**FastAPI**
```
POST /runs                  body: brief → {run_id}   (runs in background task)
GET  /runs/{id}             status, progress, cost
GET  /runs/{id}/report      md or json
GET  /health
```
No auth/multi-tenant in MVP. Bind to localhost by default.

**Brief file example**
```yaml
name: dental_ai_receptionist_us
product: AI receptionist / virtual front-desk for dental clinics
industry: dental
target_region: US
goal: Identify emerging opportunities and unmet needs
competitor_seeds: []
subreddits_hint: [dentistry, dentalhygiene, smallbusiness]
max_age_months: 24
budget: { max_usd: 1.0, max_docs: 400 }
```

---

## 12. Cost-control checklist (must all be implemented)

- [ ] Funnel: raw → clean → dedupe → filter → embed → top 50 docs → top 20 chunks → Gemini
- [ ] Only filtered docs are embedded; embeddings cached by content hash
- [ ] Raw fetch cache (disk) with TTL; Trends cache ≥ 24h
- [ ] BigQuery `maximum_bytes_billed` + dry run
- [ ] Hard caps: docs per source, tokens per call, USD per run
- [ ] Structured JSON output, low `max_output_tokens`
- [ ] ~7–9 Gemini calls per run, no per-document LLM calls
- [ ] Deterministic verification before any LLM verification
- [ ] Per-run cost report (`llm_calls` table) printed at the end
- [ ] Dev mode uses recorded fixtures: **no live web or Gemini calls in tests**

---

## 13. Security, compliance, ethics

- Secrets only in `.env` (gitignored); `.env.example` has placeholders.
- Service account least privilege; no owner/editor roles.
- Respect `robots.txt` and site terms; no paywall/CAPTCHA bypass.
- No personal data stored; redact PII at ingestion. Do not target individuals.
- The target vertical may involve health data (e.g., dental → HIPAA in the US). This tool researches **markets**, not patient data. Any regulatory notes in the report come from cited evidence and are labeled "not legal advice".
- Reddit and other platform terms must be checked before commercial production use.

---

## 14. Testing & evaluation

- **Unit:** URL normalization, dedupe, filter, chunking, trend math, confidence formula, quote matching.
- **Integration (offline):** full graph with fixtures and a **fake Gemini client** returning canned JSON.
- **Golden run:** one saved dataset for the dental brief → expected report shape.
- **Quality gates for MVP acceptance:**
  - 100% of findings in the report have valid evidence IDs
  - 0 quotes that fail substring/fuzzy verification
  - ≥ 95% of report sentences with claims carry a citation
  - Every finding has a confidence label
  - Run cost printed and ≤ configured budget
  - A run with one failing source (e.g., Trends down) still completes with a warning

---

## 15. Build phases (each ends with a STOP for my review)

**Phase 0: Scaffold.** Folder, pyproject, settings, `.env.example`, `.gitignore`, docker-compose (Postgres+pgvector), migrations, `insights db init`. *Acceptance: DB comes up locally, tables created.*

**Phase 1: Core plumbing.** Pydantic models, settings, budget guard, Vertex client wrapper (with fake client), embeddings wrapper. *Acceptance: unit tests pass offline. One tiny live Vertex smoke test only after I approve.*

**Phase 2: Collectors + processing.** Base collector, RSS/News, Web, Reddit, Trends adapter, Patents (dry-run mode), Public data, clean/dedupe/filter/chunk/verify_source, storage. *Acceptance: fixtures produce stored, deduped chunks; live collection only with my approval and tiny limits.*

**Phase 3: Retrieval + analysis.** Vector store, MMR retrieval, trend math, four analysis calls, prompts. *Acceptance: with fake Gemini, findings carry evidence IDs.*

**Phase 4: Verification + confidence + report.** Deterministic checks, entailment pass, confidence formula, report renderer, loop-back edge. *Acceptance: quality gates in §14 pass on fixtures.*

**Phase 5: Interfaces.** LangGraph assembly, CLI, FastAPI. *Acceptance: `insights run --dry-run` and fixture-based full run work.*

**Phase 6: First real run** (only after my explicit go-ahead): dental brief, tiny caps, review cost + report quality together.

**Phase 7 (later, not now):** Streamlit dashboard, PDF export, Qdrant, scheduling, Batch prediction.

---

## 16. Environment variables (`.env.example`)

```
GOOGLE_CLOUD_PROJECT=
GOOGLE_CLOUD_LOCATION=us-central1
GOOGLE_APPLICATION_CREDENTIALS=        # path to service account JSON (optional if ADC)
GEMINI_MODEL_LITE=
GEMINI_MODEL_FAST=
GEMINI_MODEL_PRO=
EMBEDDING_MODEL=
EMBEDDING_DIM=768
DATABASE_URL=postgresql+psycopg://insights:insights@localhost:5432/insights
REDDIT_CLIENT_ID=
REDDIT_CLIENT_SECRET=
REDDIT_USER_AGENT=insights-research/0.1
BQ_MAX_BYTES_BILLED=1000000000
MAX_USD_PER_RUN=1.0
```

---

## 17. Explicitly out of scope (do NOT build)

Authentication/multi-tenant, payments, frontend beyond FastAPI JSON, Streamlit (until Phase 7), PDF export (until Phase 7), scheduling/cron, Kubernetes/Terraform/Cloud Run deployment, non-English sources, any LLM provider other than Vertex Gemini, per-document LLM classification, browser automation of logged-in sites, GitHub/CI setup.

---

## 18. Definition of done (MVP)

For the dental brief, one command produces `report.md` + `report.json` with cited, verified, confidence-labeled findings, within budget, resumable on failure, fully tested offline, with cost printed, and documented in `README.md` (setup, run, config, cost tuning).
