import asyncio
from datetime import datetime, timedelta, timezone

from google.cloud import bigquery

from insights.core.models import RawDocument, utcnow
from insights.llm.cache import DiskCache
from insights.processing.clean import clean

SQL = """
SELECT publication_number, publication_date,
 (SELECT text FROM UNNEST(title_localized) WHERE language='en' LIMIT 1) AS title,
 (SELECT text FROM UNNEST(abstract_localized) WHERE language='en' LIMIT 1) AS abstract
FROM `patents-public-data.patents.publications`
WHERE publication_date >= @since
 AND country_code = @country
 AND EXISTS (SELECT 1 FROM UNNEST(cpc) c WHERE EXISTS
   (SELECT 1 FROM UNNEST(@cpcs) prefix WHERE STARTS_WITH(c.code, prefix)))
 AND EXISTS (SELECT 1 FROM UNNEST(abstract_localized) a WHERE a.language='en' AND EXISTS
   (SELECT 1 FROM UNNEST(@keywords) keyword WHERE STRPOS(LOWER(a.text), LOWER(keyword)) > 0))
LIMIT @limit
"""


class PatentsCollector:
    name = "patent"

    def __init__(
        self, settings, brief, dry_run=False, client=None, budget=None, repo=None, run_id=None
    ):
        self.settings, self.brief, self.dry_run, self.client = settings, brief, dry_run, client
        self.budget, self.repo, self.run_id = budget, repo, run_id
        self.warnings = []
        self.cache = DiskCache(settings.data_dir / "cache/patents")

    async def collect(self, plan, limits):
        if not plan.patent_keywords or not plan.patent_cpc:
            self.warnings.append(
                "patents skipped: both CPC filters and keywords required to bound scanning"
            )
            return []
        if self.client is None and not self.settings.live_enabled:
            return []
        key = f"{self.brief.target_region}:{self.brief.max_age_months}:{plan.model_dump_json()}:{limits.max_docs_per_source}"
        cached = self.cache.get(key, self.settings.cache_ttl_hours * 3600)
        if cached is not None and not self.dry_run:
            return [RawDocument.model_validate(doc) for doc in cached]
        docs = await asyncio.to_thread(self._collect, plan, limits)
        if not self.dry_run:
            self.cache.put(key, [doc.model_dump(mode="json") for doc in docs])
        return docs

    def _collect(self, plan, limits):
        client = self.client or bigquery.Client(project=self.settings.google_cloud_project)
        country = {"UK": "GB", "EU": "EP"}.get(self.brief.target_region, self.brief.target_region)
        params = [
            bigquery.ScalarQueryParameter(
                "since",
                "INT64",
                int((utcnow() - timedelta(days=self.brief.max_age_months * 31)).strftime("%Y%m%d")),
            ),
            bigquery.ScalarQueryParameter("country", "STRING", country),
            bigquery.ArrayQueryParameter("keywords", "STRING", plan.patent_keywords),
            bigquery.ArrayQueryParameter("cpcs", "STRING", plan.patent_cpc),
            bigquery.ScalarQueryParameter("limit", "INT64", limits.max_docs_per_source),
        ]
        config = bigquery.QueryJobConfig(
            dry_run=True,
            use_query_cache=False,
            query_parameters=params,
            maximum_bytes_billed=self.settings.bq_max_bytes_billed,
        )
        job = client.query(SQL, job_config=config)
        if job.total_bytes_processed > self.settings.bq_max_bytes_billed:
            raise ValueError("Patent dry run exceeds maximum bytes billed")
        self.warnings.append(
            f"Patent dry run estimated {job.total_bytes_processed} bytes; maximum bytes billed is enforced."
        )
        if self.dry_run:
            return []
        if self.budget is None or self.repo is None:
            raise ValueError("A persistent budget ledger is required before a billed BigQuery job")
        with self.budget.lock:
            # Reserve the entire byte ceiling, not only the dry-run estimate. The pricing
            # entry is USD per million bytes; token counts remain unaffected.
            cost = self.budget.price("bigquery", self.settings.bq_max_bytes_billed, 0)
            self.budget.reserve_external(cost)
            self.repo.log_call(self.run_id, "research", "bigquery", "bytes_reservation", 0, 0, cost)
            self.budget.record(0, 0, cost)
        config.dry_run = False
        return [
            RawDocument(
                url=f"https://patents.google.com/patent/{row.publication_number}",
                title=clean(row.title or "Patent publication"),
                content=clean(row.abstract or ""),
                kind="patent",
                published_at=datetime.strptime(str(row.publication_date), "%Y%m%d").replace(
                    tzinfo=timezone.utc
                ),
                meta={
                    "organization": "Patents public dataset",
                    "publication_number": row.publication_number,
                },
            )
            for row in client.query(SQL, job_config=config).result()
        ]
