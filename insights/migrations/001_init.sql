CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS research_runs (
 id uuid PRIMARY KEY, brief jsonb NOT NULL, status text NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now(), finished_at timestamptz,
 token_in bigint NOT NULL DEFAULT 0, token_out bigint NOT NULL DEFAULT 0,
 cost_usd numeric NOT NULL DEFAULT 0, error text, progress text, state jsonb
);
CREATE TABLE IF NOT EXISTS sources (
 id serial PRIMARY KEY, domain text NOT NULL, tier smallint NOT NULL CHECK(tier BETWEEN 1 AND 4),
 kind text NOT NULL, UNIQUE(domain, kind)
);
CREATE TABLE IF NOT EXISTS documents (
 id serial PRIMARY KEY, run_id uuid NOT NULL REFERENCES research_runs(id),
 source_id integer NOT NULL REFERENCES sources(id), url text NOT NULL, url_norm text NOT NULL,
 title text NOT NULL, author text, published_at timestamptz, fetched_at timestamptz NOT NULL,
 content text NOT NULL, content_hash text NOT NULL, lang text NOT NULL, meta jsonb NOT NULL,
 relevance_score real NOT NULL, status text NOT NULL, UNIQUE(run_id, url_norm)
);
CREATE INDEX IF NOT EXISTS documents_hash ON documents(run_id, content_hash);
CREATE TABLE IF NOT EXISTS chunks (
 id serial PRIMARY KEY, document_id integer NOT NULL REFERENCES documents(id), idx integer NOT NULL,
 text text NOT NULL, token_count integer NOT NULL, embedding vector(768), UNIQUE(document_id, idx)
);
CREATE INDEX IF NOT EXISTS chunks_embedding_hnsw ON chunks USING hnsw (embedding vector_cosine_ops);
CREATE TABLE IF NOT EXISTS evidence (
 id serial PRIMARY KEY, run_id uuid NOT NULL REFERENCES research_runs(id),
 chunk_id integer NOT NULL REFERENCES chunks(id), document_id integer NOT NULL REFERENCES documents(id),
 quote text NOT NULL, topic text NOT NULL, stance text NOT NULL, created_at timestamptz NOT NULL,
 UNIQUE(run_id, chunk_id, topic, quote)
);
CREATE TABLE IF NOT EXISTS findings (
 id serial PRIMARY KEY, run_id uuid NOT NULL REFERENCES research_runs(id), key text NOT NULL,
 kind text NOT NULL, title text NOT NULL, summary text NOT NULL, evidence_ids integer[] NOT NULL,
 derived_from jsonb NOT NULL, risks text NOT NULL, confidence_score real NOT NULL,
 confidence_label text NOT NULL, verified boolean NOT NULL, notes text NOT NULL, UNIQUE(run_id, key)
);
CREATE TABLE IF NOT EXISTS llm_calls (
 id serial PRIMARY KEY, run_id uuid NOT NULL REFERENCES research_runs(id), node text NOT NULL,
 model text NOT NULL, purpose text NOT NULL, tokens_in integer NOT NULL, tokens_out integer NOT NULL,
 cost_usd numeric NOT NULL, cached boolean NOT NULL, created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS reports (
 id serial PRIMARY KEY, run_id uuid NOT NULL UNIQUE REFERENCES research_runs(id),
 markdown text NOT NULL, json jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT now()
);
