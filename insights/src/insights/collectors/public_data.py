import csv
import io
import json

from insights.collectors.web import extract
from insights.core.models import RawDocument
from insights.processing.clean import clean


class PublicDataCollector:
    name = "gov"

    def __init__(self, fetcher, urls):
        self.fetcher, self.urls = fetcher, urls
        self.warnings = []

    async def collect(self, plan, limits):
        docs = []
        for url in self.urls[: limits.max_docs_per_source]:
            try:
                body = await self.fetcher.fetch(url)
                if url.split("?")[0].endswith(".json"):
                    content = json.dumps(json.loads(body), ensure_ascii=False)
                elif url.split("?")[0].endswith(".csv"):
                    content = "\n".join(
                        " | ".join(row) for row in list(csv.reader(io.StringIO(body)))[:1000]
                    )
                else:
                    doc = extract(body, url)
                    doc.kind = "gov"
                    doc.meta["is_report"] = True
                    docs.append(doc)
                    continue
                docs.append(
                    RawDocument(
                        url=url,
                        title="Public dataset",
                        content=clean(content),
                        kind="gov",
                        meta={"is_report": True},
                    )
                )
            except Exception as exc:
                self.warnings.append(f"public data: skipped ({type(exc).__name__})")
        return docs
