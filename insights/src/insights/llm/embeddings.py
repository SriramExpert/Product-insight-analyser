import hashlib
import math
import re

from google.genai import types

from insights.llm.cache import DiskCache


class Embeddings:
    def __init__(self, settings, budget, repo, run_id, sdk=None, fixture=False):
        self.settings, self.budget, self.repo, self.run_id = settings, budget, repo, run_id
        self.sdk, self.fixture = sdk, fixture
        self.cache = DiskCache(settings.data_dir / "cache/embeddings")

    def embed(self, texts, task="RETRIEVAL_DOCUMENT"):
        model = "fixture-embedding" if self.fixture else self.settings.embedding_model
        result = []
        for start in range(0, len(texts), 16):
            batch = texts[start : start + 16]
            keys = [f"{model}:{self.settings.embedding_dim}:{task}:{text}" for text in batch]
            vectors = [self.cache.get(key) for key in keys]
            missing = [i for i, vector in enumerate(vectors) if vector is None]
            if missing:
                contents = [batch[i] for i in missing]
                if self.fixture:
                    fresh = [self.fake_vector(text) for text in contents]
                else:
                    self.settings.require_live()
                    # Billable character-based embedding rates should be configured per million
                    # characters; bytes conservatively bound both tokens and characters.
                    bound = sum(len(text.encode()) for text in contents)
                    with self.budget.lock:
                        cost = self.budget.check(model, bound, 0)
                        self.repo.log_call(
                            self.run_id, "research", model, "embedding_reservation", bound, 0, cost
                        )
                        self.budget.record(bound, 0, cost)
                        response = self.sdk.models.embed_content(
                            model=model,
                            contents=contents,
                            config=types.EmbedContentConfig(
                                output_dimensionality=768, task_type=task
                            ),
                        )
                        fresh = [entry.values for entry in response.embeddings]
                if len(fresh) != len(missing):
                    raise ValueError("Embedding batch length mismatch")
                for i, vector in zip(missing, fresh, strict=True):
                    if len(vector) != 768 or not all(math.isfinite(v) for v in vector):
                        raise ValueError("Invalid embedding dimensions or nonfinite values")
                    vectors[i] = vector
                    self.cache.put(keys[i], vector)
            result.extend(vectors)
        return result

    @staticmethod
    def fake_vector(text):
        vector = [0.0] * 768
        for token in re.findall(r"[a-z]+", text.lower()):
            index = int(hashlib.sha256(token.encode()).hexdigest()[:8], 16) % 768
            vector[index] += 1
        return vector
