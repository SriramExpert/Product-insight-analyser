import asyncio
from datetime import datetime
from urllib.parse import urljoin, urlsplit

import trafilatura
from bs4 import BeautifulSoup

from insights.core.models import RawDocument
from insights.processing.clean import clean, redact


def extract(html, url):
    soup = BeautifulSoup(html, "html.parser")
    language = soup.html.get("lang", "en") if soup.html else "en"
    title = clean(soup.title.get_text()) if soup.title else url
    date_meta = soup.find("meta", attrs={"property": "article:published_time"})
    published = None
    if date_meta:
        try:
            published = datetime.fromisoformat(date_meta.get("content", "").replace("Z", "+00:00"))
        except ValueError:
            pass
    organization = soup.find("meta", attrs={"property": "og:site_name"})
    content = trafilatura.extract(html, include_comments=False, include_tables=True)
    if not content:
        for tag in soup(["script", "style", "nav", "footer", "header", "form"]):
            tag.decompose()
        content = soup.get_text(" ", strip=True)
    return RawDocument(
        url=url,
        title=title,
        content=clean(content),
        lang=language,
        published_at=published,
        meta={"organization": organization.get("content") if organization else None},
    )


class WebCollector:
    name = "web"

    def __init__(self, fetcher, seeds, discovered=None):
        self.fetcher, self.seeds = fetcher, seeds
        self.discovered = discovered if discovered is not None else []
        self.warnings = []

    async def collect(self, plan, limits):
        urls = list(self.discovered)
        for seed in self.seeds:
            for path in ["", "pricing", "features", "blog"]:
                urls.append(urljoin(seed.rstrip("/") + "/", path))
        docs = []
        for url in list(dict.fromkeys(urls))[: limits.max_docs_per_source]:
            try:
                html = await self.fetcher.fetch(url)
                doc = await asyncio.to_thread(extract, html, url)
                if len(doc.content) < self.fetcher.settings.min_document_chars:
                    if self.fetcher.settings.dynamic_pages:
                        doc = extract(await self.render_dynamic(url), url)
                    if len(doc.content) < self.fetcher.settings.min_document_chars:
                        self.warnings.append("web: insufficient static text; JS-only page skipped")
                        continue
                docs.append(doc)
            except Exception as exc:
                self.warnings.append(f"web: source skipped ({type(exc).__name__})")
        return docs

    async def render_dynamic(self, url):
        from playwright.async_api import async_playwright

        host = urlsplit(url).hostname
        requests = 0
        async with async_playwright() as browser_factory:
            browser = await browser_factory.chromium.launch(headless=True)
            try:
                context = await browser.new_context(service_workers="block", accept_downloads=False)

                async def route_request(route):
                    nonlocal requests
                    request = route.request
                    if (
                        request.method != "GET"
                        or urlsplit(request.url).hostname != host
                        or requests >= 20
                    ):
                        await route.abort()
                        return
                    requests += 1
                    try:
                        body = await self.fetcher.fetch(request.url)
                        content_type = {
                            "document": "text/html",
                            "script": "application/javascript",
                            "stylesheet": "text/css",
                            "xhr": "application/json",
                            "fetch": "application/json",
                        }.get(request.resource_type)
                        if not content_type:
                            await route.abort()
                            return
                        await route.fulfill(body=body, content_type=content_type)
                    except Exception:
                        await route.abort()

                await context.route("**/*", route_request)
                page = await context.new_page()
                await page.goto(url, wait_until="networkidle", timeout=20000)
                html = redact(await page.content())
                if len(html.encode()) > 2_000_000 or any(
                    marker in html.lower()
                    for marker in [
                        "verify you are human",
                        "subscribe to continue",
                        "sign in to continue",
                    ]
                ):
                    raise ValueError("Restricted or oversized rendered page")
                self.fetcher.cache.put("rendered:" + url, {"body": html})
                return html
            finally:
                await browser.close()
