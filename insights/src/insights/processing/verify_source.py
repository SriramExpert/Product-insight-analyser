from urllib.parse import urlsplit


def independent_domain(host):
    parts = host.lower().split(".")
    suffix = ".".join(parts[-2:])
    common_two_part_suffixes = {
        "co.uk",
        "org.uk",
        "gov.uk",
        "com.au",
        "org.au",
        "gov.au",
        "co.nz",
        "co.in",
    }
    return ".".join(parts[-3:]) if suffix in common_two_part_suffixes else suffix


def verify_source(doc, tiers):
    parsed = urlsplit(doc.url)
    domain = (parsed.hostname or "").lower().removeprefix("www.")
    tier = next(
        (tier for host, tier in tiers.items() if domain == host or domain.endswith("." + host)),
        None,
    )
    if tier is None and (
        domain.endswith(".gov") or domain.endswith(".edu") or domain.endswith(".gov.uk")
    ):
        tier = 1
    flags = []
    if tier is None:
        flags.append("unknown_domain")
        tier = 4 if doc.kind == "reddit" else 3
    if parsed.scheme != "https":
        flags.append("http_only")
    if not doc.published_at:
        flags.append("missing_date")
    if not doc.meta.get("organization"):
        flags.append("missing_organization")
    return independent_domain(domain), tier, flags
