import asyncio
import ipaddress
import socket
import time
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx

from insights.llm.cache import DiskCache
from insights.processing.clean import redact
from insights.processing.verify_source import independent_domain

USER_AGENT = "InsightsResearch/0.1 (public market research; respects robots.txt)"


@dataclass
class Limits:
    max_docs_per_source: int
    max_total_docs: int


class Collector(Protocol):
    async def collect(self, plan, limits) -> list: ...


class SourceUnavailable(RuntimeError):
    pass


class SafeFetcher:
    def __init__(self, settings, transport=None):
        self.settings = settings
        self.client = httpx.AsyncClient(
            timeout=20,
            follow_redirects=False,
            headers={"User-Agent": USER_AGENT},
            transport=transport,
        )
        self.offline_transport = transport is not None
        self.cache = DiskCache(settings.data_dir / "cache/raw")
        self.robots = {}
        self.locks = {}
        self.last = {}
        self.delays = {}

    async def close(self):
        await self.client.aclose()

    async def safe_url(self, url):
        p = urlsplit(url)
        if (
            p.scheme not in {"https", "http"}
            or not p.hostname
            or p.username
            or p.password
            or p.port not in {None, 80, 443}
        ):
            raise SourceUnavailable("Unsafe or unsupported source URL")
        if self.offline_transport:
            return
        addresses = await asyncio.to_thread(socket.getaddrinfo, p.hostname, p.port or 443)
        if not addresses or any(
            not ipaddress.ip_address(entry[4][0]).is_global for entry in addresses
        ):
            raise SourceUnavailable("Non-public source address blocked")

    async def request(self, url):
        await self.safe_url(url)
        host = independent_domain(urlsplit(url).hostname)
        lock = self.locks.setdefault(host, asyncio.Lock())
        async with lock:
            for attempt in range(3):
                await asyncio.sleep(
                    max(0, self.last.get(host, 0) + self.delays.get(host, 0.5) - time.monotonic())
                )
                self.last[host] = time.monotonic()
                async with self.client.stream("GET", url) as response:
                    if response.status_code == 429 or response.status_code >= 500:
                        if attempt == 2:
                            raise SourceUnavailable(
                                f"Source unavailable: HTTP {response.status_code}"
                            )
                        await asyncio.sleep(2**attempt)
                        continue
                    body = bytearray()
                    async for part in response.aiter_bytes():
                        body.extend(part)
                        if len(body) > 2_000_000:
                            raise SourceUnavailable("Source exceeds 2 MB fetch limit")
                    return (
                        response.status_code,
                        dict(response.headers),
                        body.decode("utf-8", errors="replace"),
                    )

    async def allowed(self, url):
        p = urlsplit(url)
        origin = f"{p.scheme}://{p.netloc}"
        if origin not in self.robots:
            cached = self.cache.get(origin + "/robots.txt", 86400)
            if cached is None:
                status, _, body = await self.request(origin + "/robots.txt")
                if status == 404:
                    body = "User-agent: *\nAllow: /"
                elif status != 200:
                    raise SourceUnavailable(
                        "robots.txt unavailable; skipping source conservatively"
                    )
                cached = {"text": body}
                self.cache.put(origin + "/robots.txt", cached)
            parser = RobotFileParser()
            parser.parse(cached["text"].splitlines())
            self.robots[origin] = parser
            delay = parser.crawl_delay(USER_AGENT) or parser.crawl_delay("*") or 0.5
            rate = parser.request_rate(USER_AGENT) or parser.request_rate("*")
            if rate:
                delay = max(delay, rate.seconds / rate.requests)
            host = independent_domain(p.hostname)
            self.delays[host] = max(0.5, delay, self.delays.get(host, 0.5))
        return self.robots[origin].can_fetch(USER_AGENT, url)

    async def fetch(self, url):
        if not self.offline_transport and not self.settings.live_enabled:
            raise SourceUnavailable("Live collection disabled")
        for _ in range(6):
            await self.safe_url(url)
            if not await self.allowed(url):
                raise SourceUnavailable("robots.txt disallows this path")
            cached = self.cache.get(url, self.settings.cache_ttl_hours * 3600)
            if cached is not None:
                return cached["body"]
            status, headers, body = await self.request(url)
            if status in {301, 302, 303, 307, 308}:
                url = urljoin(url, headers.get("location", ""))
                continue
            if status != 200:
                raise SourceUnavailable(f"Source rejected: HTTP {status}")
            if any(
                marker in body.lower()
                for marker in [
                    "verify you are human",
                    "g-recaptcha",
                    "subscribe to continue",
                    "sign in to continue",
                    '"isaccessibleforfree":false',
                    '"isaccessibleforfree": false',
                ]
            ):
                raise SourceUnavailable(
                    "Restricted, paywalled or CAPTCHA-protected content skipped"
                )
            body = redact(body)
            self.cache.put(url, {"body": body})
            return body
        raise SourceUnavailable("Too many redirects")
