# INSIGHTS

Evidence-first product trend and opportunity research for a configurable industry and region. The local MVP provides a CLI, FastAPI, a LangGraph workflow, PostgreSQL/pgvector storage, and cited Markdown/JSON reports. Vertex Gemini is the only live generation provider.

The offline demo is fully runnable without Google credentials. Its dataset and model responses are **synthetic test fixtures**, clearly marked in both report formats; they are not market research.

## Quick start — offline

From this `insights/` directory, on Windows PowerShell:

```powershell
uv sync --locked --extra dev
.venv\Scripts\insights.exe run --brief config/briefs/dental_ai_receptionist_us.yaml --dry-run
.venv\Scripts\insights.exe run --brief config/briefs/dental_ai_receptionist_us.yaml --fixture
```

On macOS/Linux use `.venv/bin/insights` instead. `uv` creates the environment inside this directory; no global Python packages are needed.

The command prints the run ID, verified finding count, cost, warnings, and report directory. It writes `reports/<run-id>/report.md` and `report.json`. Fixture runs use `data/fixtures.sqlite`, deterministic fake embeddings, and fake structured Gemini responses. No source collector, paid API, or live model is invoked in fixture mode. A failed Trends source is deliberately included in the golden scenario.

```powershell
.venv\Scripts\insights.exe report --run-id <id> --format md --fixture
.venv\Scripts\insights.exe report --run-id <id> --format json --fixture
.venv\Scripts\insights.exe cost --run-id <id> --fixture
.venv\Scripts\insights.exe run --resume <id> --fixture
.venv\Scripts\insights.exe serve --fixture
```

The API binds to `127.0.0.1:8000`; interactive API documentation is at `/docs`.

## Makefile shortcuts

GNU Make is supported on Windows and macOS/Linux. From this directory:

```text
make help
make setup
make check
make dry-run
make run
make api PORT=8000
```

From the parent workspace, use `make -C insights <target>`. Run `make setup` once before Python targets; other targets use the installed environment without syncing dependencies. `make run` and `make api` use offline fixtures. `make run-live` and `make api-live` use the live configuration described below.

Use `make db-init` to start and initialize local PostgreSQL, `make test-postgres` to include the database integration test, and `make db-stop` to stop PostgreSQL while preserving its data. Docker must be running for database targets. Inspect a fixture run with `make report RUN_ID=<id> FORMAT=json`, `make cost RUN_ID=<id>`, or `make resume RUN_ID=<id>`. Override the brief with `BRIEF=path/to/brief.yaml`.

## Local PostgreSQL

```powershell
docker compose up -d --wait
.venv\Scripts\insights.exe db init
```

The compose file starts **only PostgreSQL 16 with pgvector**, bound to localhost. The migration is idempotent and creates the eight application tables, constraints, and a 768-dimensional HNSW cosine index. LangGraph creates its own checkpoint tables on first PostgreSQL-backed execution. Local database credentials in the compose file are development defaults.

```powershell
docker compose stop
```

This stops the database without deleting its named volume. Do not delete that volume if you want to retain research runs and checkpoints.

## Configuration and briefs

`config/*.yaml` uses **JSON-compatible YAML**, so configuration needs no additional YAML library. Edit these files using JSON syntax (double quotes, no comments or trailing commas). A conventional indentation-based YAML file produces an explicit validation error. `config/briefs/dental_ai_receptionist_us.yaml` is the reference brief; product, industry, region, goal, seeds, and source URLs all come from that file.

Precedence: explicit CLI overrides, environment / `.env`, configuration file, built-in defaults. `.env.example` documents supported environment variables. Real `.env`, caches, reports, virtual environments, and credentials must not be committed.

- Budgets: `budget.max_usd`, `budget.max_docs` in the brief; global USD/token/document caps and per-source limits in settings. `--max-usd` explicitly overrides the CLI run's USD allowance.
- Retrieval: top 200 vector candidates → top 50 weighted documents → at most 20 MMR chunks, at most three per document. The input byte/token allowance may reduce this further.
- Processing: English heuristic, email/telephone/username redaction, normalized URLs, SHA-256 and SimHash deduplication, relevance and age filtering, source flags, overlapping 320-token-estimated chunks.
- Source tiers: edit `config/source_tiers.yaml`. Unknown domains receive a conservative tier and a limitation flag.
- Confidence: configurable weights for independent domains, tier, recency, entailment and source types. High ≥ 0.75, Medium ≥ 0.5, Low < 0.5. Missing Trends data reduces trend confidence.
- Region: include a concrete target region, preferably `US`, `GB`, `CA`, `AU`, or a country code. It participates in search queries and provider requests. Currency/units are retained as sourced.

## Live Vertex setup — not required for the demo

No Google Cloud resources, IAM roles, APIs, billing settings, or credentials are created by this project. Use an already configured project and Application Default Credentials, with Vertex AI User and, if using patents, BigQuery Job User plus any dataset permissions your organization requires. Do not grant owner/editor roles.

Before a real run:

1. Verify available Vertex model IDs, regional availability, pricing, output caps, and the response-schema behavior for your selected models. No stale model IDs or rates are shipped as defaults.
2. Populate `GOOGLE_CLOUD_PROJECT`, `GOOGLE_CLOUD_LOCATION`, `GEMINI_MODEL_LITE`, `GEMINI_MODEL_FAST`, and `EMBEDDING_MODEL`. Set `GEMINI_MODEL_PRO` only if `use_pro` is enabled. Use ADC, or point `GOOGLE_APPLICATION_CREDENTIALS` at an existing service-account file outside the repository. AI Studio API keys are rejected.
3. Add verified rates keyed by the exact model IDs in `config/settings.yaml` under `pricing`. Generation rates use `input` and `output` USD per million tokens. Embedding `input` is USD per million billable characters for character-priced models; UTF-8 bytes are reserved conservatively. For a token-priced embedding model, use its per-million-token rate; bytes also upper-bound this allowance. Reserve using the highest applicable tier, without assuming discounts or free allowances.
4. If enabling patents, add a `bigquery` pricing entry with `input` USD per million bytes scanned and set `BQ_MAX_BYTES_BILLED`. The full byte ceiling is reserved against the same run USD cap before a billed query. BigQuery always dry-runs first and also applies `maximum_bytes_billed` to execution. Missing pricing skips the source with a warning instead of issuing an unbudgeted query.
5. Set `PRICING_CONFIRMED=true` and `LIVE_ENABLED=true`. Start with a tiny brief document cap and a small USD cap, inspect the cost ledger, and review report quality before increasing either.

Example pricing **shape only**, not rates to use:

```json
{
  "your-generation-model-id": {"input": 0.0, "output": 0.0},
  "your-embedding-model-id": {"input": 0.0},
  "bigquery": {"input": 0.0}
}
```

Replace every zero with a verified applicable rate. Run the same CLI command without `--fixture` to use PostgreSQL and live services. The dry-run command always uses a stub planner, makes zero network calls, prints collection limits and a conservative seven-call generation estimate, and reports an unknown USD estimate when rates are absent. The estimate excludes embeddings and patents; the actual shared budget guard includes them.

## Source access and deliberate limitations

- **Web/RSS/public data:** `httpx`, trafilatura/BeautifulSoup and feedparser. HTTP fetching checks robots rules, respects crawl delays, uses an identifying User-Agent, rate limits domains, retries 429/5xx, caps response size and redirects, caches redacted responses, and skips recognized paywalls/CAPTCHAs. Public URLs can be HTML, CSV, or JSON. Seed competitor pages include home, pricing, features, and blog; RSS supplies discovered URLs. Some Google News links may not expose an accessible article and are skipped rather than bypassed.
- **Reddit:** official read-only PRAW API; absent credentials produce a warning. Only post text and a small top-comment sample are kept, with no usernames or author identifiers. Commercial terms and access must be checked by the operator before production. API access follows the provider's rate limiting; robots handling applies to scraped HTTP sources, not official APIs.
- **Trends:** the provider interface, official-client injection boundary, ≥24-hour cache and failure degradation are implemented. **A live Google Trends connection is not configured or verified.** `OfficialTrendsProvider(query=...)` accepts an approved async client callback returning `[{term, dates, values, url}]`; `PytrendsProvider` explicitly reports unavailable because its unofficial client is outside the approved dependency list. No Google endpoint or access entitlement is guessed. Offline tests prove the research run completes when this source is unavailable.
- **Patents:** parameterized BigQuery public-dataset query, date/country/CPC/keyword filters, selected English columns, dry-run and byte cap. Patent URLs are citations only; Google Patents pages are never scraped.
- **Optional dynamic pages:** off by default. Install the `dynamic` extra and Playwright Chromium separately only if needed, then set `dynamic_pages=true`. The fallback routes same-host GET requests through the same safe fetcher, blocks service workers and downloads, and limits requests. The browser path has not been live-tested; static pages remain the default.
- **Privacy/language:** deterministic redaction and English heuristics cannot recognize every personal identifier or ambiguous language. Sources should be curated for public market research, never patient or individual records. Author names are dropped. Subdomain independence uses a conservative common-suffix heuristic, not a full public-suffix database.
- **Deployment:** local single-workspace MVP only. No authentication, tenancy, frontend, PDF, scheduling, CI, deployment, or other Phase 7 features are included. API background jobs are in-process; after a process crash, resume by run ID using the CLI.

## Cost control, verification and recovery

The usual fixture run makes seven logical Gemini calls: plan, four analyses, one entailment batch, and synthesis. A single gap-research loop can add analysis/verification calls; the token and USD caps still apply. There are no per-document generation calls.

Only retained documents are embedded. Embeddings are cached by model, dimension, task and content; generation caches include model, prompt, schema and output cap. Source caches expire by TTL. The SDK's internal retries are disabled so each wrapper retry has its own recorded reservation. A possible charge after a timeout remains conservatively recorded. Successful generation reconciles reservations against returned usage; negative reconciliation ledger entries are refunds of reservations, not negative provider bills. Embedding and BigQuery reservations remain conservative ceilings.

Every finding must pass same-run chunk ownership, quote matching, numeric checks and source requirements before the single batched entailment call. Fuzzy quote matching requires ≥0.9 similarity and stores the exact matched source substring. Unsupported findings and opportunities with unsupported dependencies are dropped. Confidence is computed in code. Synthesis selects exact verified summaries and attaches their citations; novel model prose is discarded. Regulatory conclusions appear only when present in verified findings and are labeled not legal advice.

PostgreSQL runs use `PostgresSaver`; fixture runs persist node snapshots in SQLite. Spending is recorded transactionally before dispatch and restored from the ledger on resume. Run locks prevent two workers from spending against the same run concurrently. Use `insights run --resume <id>` (add `--fixture` for fixture runs). Budget-stopped or completed runs return their existing report; start a new run to change the brief or budget. Sources and embeddings can reuse disk caches.

## Validation

```powershell
.venv\Scripts\ruff.exe check src tests
.venv\Scripts\ruff.exe format --check src tests
.venv\Scripts\pytest.exe -q
```

Tests block external socket connections and use saved HTML/RSS/JSON, fake Gemini and mocked HTTP/BigQuery. Windows asyncio's local socket-pair connections are allowed. Tests cover processing, numeric trends, confidence, retrieval caps, budget rejection, schema/cache behavior, evidence ownership, dropped unsupported claims, synthesis safeguards, the failed-source golden run, CLI dry run, API responses, and resume after failure.

For the additional **local database-only** integration test:

```powershell
docker compose up -d --wait
$env:INSIGHTS_TEST_POSTGRES = '1'
.venv\Scripts\pytest.exe -q
Remove-Item Env:INSIGHTS_TEST_POSTGRES
```

That test applies the migration twice, writes/searches real pgvector embeddings, interrupts the graph before verification, and resumes it through a new PostgresSaver connection with fake model responses. It never calls Google or research websites.

Live Vertex/embedding smoke tests, live source collection, current provider access/pricing validation, and a client-ready real research run remain environment-dependent and have not been performed.
