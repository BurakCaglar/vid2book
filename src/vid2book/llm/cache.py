"""A small on-disk cache of model answers.

The key covers everything that decides the answer: provider, model, prompt name and
version, the rendered prompt, the schema, the effort and the images. Only the answer
text is stored; prompts and API keys never reach the cache.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

from vid2book.errors import SchemaError
from vid2book.llm.base import LlmRequest
from vid2book.schemas.base import VersionedDocument
from vid2book.workspace.io import read_json, write_json


class CachedResponse(VersionedDocument):
    key: str
    prompt: str
    prompt_version: str
    model: str
    text: str
    created_at: datetime


def cache_key(provider: str, prompt_name: str, prompt_version: str, request: LlmRequest) -> str:
    schema = request.schema.model_json_schema() if request.schema is not None else None
    payload = json.dumps(
        [
            provider,
            request.model,
            prompt_name,
            prompt_version,
            request.system,
            request.user,
            schema,
            request.effort,
            request.max_output_tokens,
            [hashlib.sha256(image.data).hexdigest() for image in request.images],
        ],
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class ResponseCache:
    def __init__(self, root: Path) -> None:
        self._root = root

    def _path(self, key: str) -> Path:
        return self._root / key[:2] / f"{key}.json"

    def get(self, key: str) -> str | None:
        path = self._path(key)
        if not path.is_file():
            return None
        try:
            return read_json(path, CachedResponse).text
        except SchemaError:
            return None  # a damaged entry is simply recomputed

    def put(self, key: str, prompt: str, prompt_version: str, model: str, text: str) -> None:
        write_json(
            self._path(key),
            CachedResponse(
                key=key,
                prompt=prompt,
                prompt_version=prompt_version,
                model=model,
                text=text,
                created_at=datetime.now(tz=UTC),
            ),
        )
