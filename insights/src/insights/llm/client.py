import json
import time
from pathlib import Path

from google import genai
from google.genai import errors, types
from pydantic import ValidationError

from insights.llm.cache import DiskCache

PROMPTS = Path(__file__).parent / "prompts"


class VertexClient:
    def __init__(self, settings, budget, repo, run_id, sdk=None):
        settings.require_live()
        self.settings, self.budget, self.repo, self.run_id = settings, budget, repo, run_id
        self.sdk = sdk or genai.Client(
            vertexai=True,
            project=settings.google_cloud_project,
            location=settings.google_cloud_location,
            http_options=types.HttpOptions(
                timeout=30000, retry_options=types.HttpRetryOptions(attempts=1)
            ),
        )
        self.cache = DiskCache(settings.data_dir / "cache/llm")

    def generate(self, purpose, payload, schema, tier="fast"):
        model = getattr(self.settings, f"gemini_model_{tier}")
        if not model:
            raise ValueError(f"Missing Vertex model for {tier}")
        system = (PROMPTS / f"{purpose}.md").read_text(encoding="utf-8")
        prompt = json.dumps(payload, ensure_ascii=False, default=str)
        key = json.dumps(
            [model, system, prompt, schema.model_json_schema(), self.settings.max_output_tokens]
        )
        cached = self.cache.get(key)
        if cached:
            result = schema.model_validate(cached)
            self.repo.log_call(self.run_id, purpose, model, purpose, 0, 0, 0, True)
            return result
        schema_retries = 0
        transport_retries = 0
        while True:
            # UTF-8 bytes are a conservative token upper bound, including the response schema.
            token_bound = (
                len((system + prompt + json.dumps(schema.model_json_schema())).encode()) + 128
            )
            if token_bound > self.settings.max_input_tokens:
                raise ValueError(f"{purpose} exceeds configured input token cap")
            with self.budget.lock:
                reserve = self.budget.check(model, token_bound, self.settings.max_output_tokens)
                # Charge the conservative reservation before dispatch. On ambiguous failures or
                # process death it remains charged, so resuming cannot erase possible spending.
                self.repo.log_call(
                    self.run_id,
                    purpose,
                    model,
                    "reservation",
                    token_bound,
                    self.settings.max_output_tokens,
                    reserve,
                )
                self.budget.record(token_bound, self.settings.max_output_tokens, reserve)
                try:
                    response = self.sdk.models.generate_content(
                        model=model,
                        contents=prompt,
                        config=types.GenerateContentConfig(
                            system_instruction=system,
                            response_mime_type="application/json",
                            response_schema=schema,
                            temperature=0.1,
                            max_output_tokens=self.settings.max_output_tokens,
                        ),
                    )
                except errors.APIError as exc:
                    if exc.code not in {429, 500, 502, 503, 504} or transport_retries >= 2:
                        raise
                    transport_retries += 1
                    time.sleep(2**transport_retries)
                    continue
                usage = response.usage_metadata
                if (
                    usage
                    and usage.prompt_token_count is not None
                    and usage.candidates_token_count is not None
                ):
                    actual_in = usage.prompt_token_count
                    actual_out = usage.candidates_token_count + (usage.thoughts_token_count or 0)
                    actual_cost = self.budget.price(model, actual_in, actual_out)
                    self.repo.log_call(
                        self.run_id,
                        purpose,
                        model,
                        "usage_reconciliation",
                        actual_in - token_bound,
                        actual_out - self.settings.max_output_tokens,
                        actual_cost - reserve,
                    )
                    self.budget.record(
                        actual_in - token_bound,
                        actual_out - self.settings.max_output_tokens,
                        actual_cost - reserve,
                    )
            try:
                result = (
                    schema.model_validate(response.parsed)
                    if response.parsed is not None
                    else schema.model_validate_json(response.text or "")
                )
                self.cache.put(key, result.model_dump(mode="json"))
                return result
            except (ValidationError, ValueError) as exc:
                if schema_retries:
                    raise ValueError(
                        f"Invalid structured output for {purpose} after one repair"
                    ) from exc
                schema_retries += 1
                prompt += (
                    "\nReturn valid JSON matching the schema. Previous validation errors: "
                    + str(
                        exc.errors(include_input=False)
                        if isinstance(exc, ValidationError)
                        else type(exc).__name__
                    )[:1200]
                )
