"""Scripted provider for tests. See docs/impl/11-core-llm.md section 3."""

from __future__ import annotations

import copy
from typing import Any, Callable

import jsonschema
from jsonschema import validators

from life.core.llm import cancel
from life.core.llm.provider import LLMError, LLMOutputError, LLMResult, Tier


class FakeProvider:
    def __init__(self, responses: dict[str, dict | list | Callable[..., dict]] | None = None):
        self.responses: dict[str, Any] = {
            task: list(r) if isinstance(r, list) else r for task, r in (responses or {}).items()
        }
        self.calls: list[dict] = []

    def _pick(self, task: str) -> Any:
        if task not in self.responses:
            raise LLMError(f"FakeProvider has no response for task {task!r}")
        response = self.responses[task]
        if isinstance(response, list):
            if not response:
                raise LLMError(f"FakeProvider response list for task {task!r} is empty")
            return response.pop(0) if len(response) > 1 else response[0]
        return response

    def run(
        self,
        task: str,
        prompt: str,
        *,
        schema: dict,
        tier: Tier = "normal",
        files: dict[str, str] | None = None,
        timeout: int = 900,
        images: list | None = None,
    ) -> LLMResult:
        cancel.check()  # a stopped chat turn makes no more calls
        self.calls.append({"task": task, "prompt": prompt, "schema": schema, "tier": tier, "files": files,
                           "images": list(images or [])})
        response = self._pick(task)
        if isinstance(response, BaseException):
            raise response
        if callable(response):
            response = response(prompt, files)
        if isinstance(response, BaseException):
            raise response
        data = copy.deepcopy(response)
        validator = validators.validator_for(schema)(schema)
        error = jsonschema.exceptions.best_match(validator.iter_errors(data))
        if error is not None:
            path = "/".join(str(p) for p in error.absolute_path) or "(root)"
            raise LLMOutputError(f"fake response for {task!r} violates the schema at {path}: {error.message}")
        return LLMResult(data=data, tier=tier, model="fake", seconds=0.0, tokens=None, workdir=None)
