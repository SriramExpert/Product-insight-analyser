import hashlib
import json
import os
import tempfile
import time
from pathlib import Path


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


class DiskCache:
    def __init__(self, directory: Path):
        self.directory = directory
        self.directory.mkdir(parents=True, exist_ok=True)

    def get(self, key, ttl_seconds=None):
        path = self.directory / f"{digest(key)}.json"
        try:
            if ttl_seconds is not None and time.time() - path.stat().st_mtime > ttl_seconds:
                return None
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def put(self, key, value):
        fd, name = tempfile.mkstemp(dir=self.directory, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(value, stream, ensure_ascii=False)
            os.replace(name, self.directory / f"{digest(key)}.json")
        finally:
            if os.path.exists(name):
                os.unlink(name)
