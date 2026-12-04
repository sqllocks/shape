"""Experimental opt-in cached model strategy. Importing makes no network calls."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from shape_claims.render import digest


class CachedModelStrategy:
    """Experimental opt-in model paraphrasing with a content-addressed disk cache.

    Live providers may not reproduce an uncached response, even with a seed. Preserve
    the cache as part of the fixture. Changed text is unvalidated by default.
    An injected client can replay recorded fixtures without the optional dependency.
    """

    def __init__(self, *, model_id: str, cache: str | Path, client=None):
        self.model_id = model_id
        self.cache = Path(cache)
        self.client = client

    def paraphrase(self, claim: str, *, seed: int) -> tuple[str, str]:
        request = {
            "format": "shape-claim-paraphrase",
            "version": 1,
            "model_id": self.model_id,
            "seed": seed,
            "claim": claim,
        }
        path = self.cache / (digest(request) + ".json")
        if path.exists():
            doc = json.loads(path.read_text(encoding="utf-8"))
            if doc["request"] != request or not isinstance(doc["response"], str):
                raise ValueError("invalid model cache record")
            return doc["response"], self.model_id
        client = self.client
        if client is None:
            try:
                from openai import OpenAI
            except ImportError:
                raise ValueError("model paraphrasing needs sqllocks-shape-claims[model]") from None
            client = OpenAI()
        result = client.chat.completions.create(
            model=self.model_id,
            seed=seed,
            temperature=0,
            messages=[
                {"role": "system", "content": "Paraphrase the claim preserving every fact."},
                {"role": "user", "content": claim},
            ],
        )
        response = result.choices[0].message.content
        if not isinstance(response, str) or not response.strip():
            raise ValueError("model returned no claim text")
        self.cache.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.cache)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump({"request": request, "response": response}, stream, sort_keys=True)
            os.replace(tmp, path)
        finally:
            Path(tmp).unlink(missing_ok=True)
        return response, self.model_id
