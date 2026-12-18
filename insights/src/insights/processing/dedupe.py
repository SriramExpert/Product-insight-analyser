import hashlib
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


def normalize_url(url):
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower().removeprefix("www.")
    port = parsed.port
    netloc = host + (f":{port}" if port and port not in {80, 443} else "")
    query = sorted(
        (k, v)
        for k, v in parse_qsl(parsed.query)
        if not k.lower().startswith("utm_")
        and k.lower() not in {"fbclid", "gclid", "ref", "source"}
    )
    return urlunsplit(
        (parsed.scheme.lower(), netloc, parsed.path.rstrip("/") or "/", urlencode(query), "")
    )


def content_hash(text):
    return hashlib.sha256(text.lower().encode()).hexdigest()


def simhash(text):
    words = re.findall(r"\w+", text.lower())
    features = [" ".join(words[i : i + 3]) for i in range(max(1, len(words) - 2))]
    accumulator = [0] * 64
    for feature in features:
        value = int(hashlib.sha256(feature.encode()).hexdigest()[:16], 16)
        for bit in range(64):
            accumulator[bit] += 1 if value & (1 << bit) else -1
    return sum(1 << bit for bit, count in enumerate(accumulator) if count >= 0)


class Deduper:
    def __init__(self):
        self.urls, self.hashes, self.fingerprints = set(), set(), []

    def duplicate(self, url, content):
        url, hashed, fingerprint = normalize_url(url), content_hash(content), simhash(content)
        duplicate = (
            url in self.urls
            or hashed in self.hashes
            or any((fingerprint ^ previous).bit_count() <= 3 for previous in self.fingerprints)
        )
        self.urls.add(url)
        self.hashes.add(hashed)
        self.fingerprints.append(fingerprint)
        return duplicate
