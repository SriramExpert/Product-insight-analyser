import logging


def configure_logging():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    # HTTP debug logs may expose query strings. Never log raw source text or credentials.
    logging.getLogger("httpx").setLevel(logging.WARNING)
