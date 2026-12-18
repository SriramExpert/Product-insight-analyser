# Paste this into Claude Code (start in PLAN MODE, not auto-accept)

---

You are implementing the project described in `insights/PROJECT_SPEC.md`. Read that file completely first. It is the single source of truth.

## Goal
Build the "insights" product trend & opportunity research engine for **foreign (non-India) B2B clients**, using **Google Vertex AI Gemini only**, as cheaply as possible. Every claim in the output must be backed by evidence.

## How to start
1. Read `insights/PROJECT_SPEC.md`.
2. Do NOT write code yet. Reply with a short plan: the file list for Phase 0, anything in the spec that is unclear or risky, and any questions.
3. Wait for my approval. Then build **one phase at a time** (spec §15). At the end of each phase, STOP, summarize what changed, show how to run the tests, and wait for my go-ahead.

## Hard rules (do not break these)

**Git / GitHub**
- Do NOT run `git push`, `git remote`, `gh`, or anything that publishes code.
- Do NOT create commits, branches, tags, or PRs unless I explicitly ask.
- Read-only git commands (`git status`, `git diff`) are fine.

**Scope**
- Work only inside the `insights/` folder. Do not touch files outside it.
- Build only what the spec says. No extra features, no refactors of unrelated things, no "nice to have" additions.
- Respect spec §17 (out of scope): no auth, no Streamlit/PDF yet, no deployment, no scheduling, no other LLM providers.
- Use only the libraries in spec §5. Ask before adding anything else.

**Cloud / money**
- Do NOT create, enable, or modify any Google Cloud resource, API, IAM role, or billing setting. If something is needed, give me the exact commands and I will run them.
- Do NOT call Vertex AI, BigQuery, Reddit, Google Trends, or any live website during development or tests. Use fixtures and a fake Gemini client.
- Exception: a tiny live smoke test (1 small Gemini call, 1 embedding call, small limits) **only after I say "approved"**.
- All BigQuery queries must use dry-run + `maximum_bytes_billed`.

**Environment**
- Use a local virtual environment inside `insights/`. No global installs, no `sudo`, no system changes.
- Never write real secrets. Only `.env.example`. Ensure `.env`, `.venv`, `data/` are in `.gitignore`.
- Docker only for local Postgres+pgvector via the provided compose file.

**Quality**
- Cost control items in spec §12 are mandatory, not optional.
- Gemini is always called with a JSON schema (Pydantic) and low temperature.
- Model IDs and pricing come from config/env, never hardcoded in logic.
- Findings without valid evidence IDs must be dropped; confidence is computed by formula, not by the LLM.
- Write tests for each module as you go. Run `ruff` and `pytest` before ending each phase.
- If something in the spec conflicts with reality (an API changed, a library is deprecated, a Trends API is unavailable), stop and tell me instead of silently choosing a workaround.

## Phase order
0 Scaffold → 1 Core plumbing → 2 Collectors + processing → 3 Retrieval + analysis → 4 Verification + confidence + report → 5 Interfaces → 6 First real run (only on my explicit go-ahead).

Begin now with step 1 and 2 only: read the spec and give me your Phase 0 plan and questions.
