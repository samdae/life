"""Claude API provider. See docs/impl/11-core-llm.md section 5.

One request per run: the prompt (files inlined) as one user message, the answer constrained to
the task's JSON schema with structured outputs, streamed so that a long extraction cannot hit a
request timeout. Opus and Sonnet requests carry server-side refusal fallbacks.
"""

from __future__ import annotations

import base64
import copy
import json
import logging
import re
import secrets
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import anthropic

from life.core.config import secrets_dir, settings, work_dir
from life.core.llm import cancel, usage
from life.core.llm.codex_cli import _validate, cleanup_workdirs
from life.core.llm.provider import (LLMCancelled, LLMError, LLMOutputError, LLMQuotaError, LLMResult, Tier,
                                inline_files)

log = logging.getLogger("life.llm.claude")

KEY_FILE = "anthropic.key"
MAX_TOKENS = 128000  # the most the 5.5 models write (Models API, 2026-12-10); thinking counts in it
MAX_RETRIES = 3  # the SDK's own retries on rate limits, overload and connection errors

# Models that take server-side refusal fallbacks ("default" routes by refusal category).
FALLBACK_BETA = "server-side-fallback-2026-07-01"
FALLBACK_MODELS = ("claude-opus-5-5", "claude-sonnet-5-5", "claude-opus-5", "claude-fable-5-2", "claude-fable-5-1")

# USD per million tokens: (input, output, cache read). Cache writes cost 1.25 x input. Checked
# against the Claude API price list of 2026-11-03; a model missing here is logged without a cost.
PRICES: dict[str, tuple[float, float, float]] = {
    "claude-opus-5-5": (4.00, 20.00, 0.20),
    "claude-sonnet-5-5": (2.00, 10.00, 0.10),
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
    "claude-opus-5": (5.00, 25.00, 0.50),
    "claude-sonnet-5": (2.00, 10.00, 0.20),
    "claude-opus-4-8": (5.00, 25.00, 0.50),
}

# Keywords structured outputs do not accept. The full schema is still checked here afterwards.
_UNSUPPORTED = ("minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf",
                "minLength", "maxLength", "pattern", "minItems", "maxItems", "uniqueItems")
_CREDIT_RE = re.compile(r"(?i)credit balance|billing|spend limit")
# A 400 saying the schema is more than structured outputs compile (the build design's schema is).
# The request then goes without `format`, with the schema in the prompt; the answer is checked
# against the full schema here all the same. Such a schema is remembered for the process.
_GRAMMAR_RE = re.compile(r"(?i)compiled grammar is too large|schema is too complex|too complex for compilation")
_PLAIN_SCHEMAS: set[str] = set()
PLAIN_SCHEMA_NOTE = ("\n\n---\n답은 아래 JSON 스키마를 따르는 JSON 객체 하나만 쓰세요. "
                     "앞뒤에 다른 글이나 코드 블록 표시를 붙이지 마세요.\n\n{schema}\n")

_NO_KEY_MESSAGE = (
    "Claude API 인증 정보가 없습니다. Claude Console에서 API 키를 만들어 secrets 폴더의 anthropic.key "
    "파일에 넣거나, `ant auth login`으로 로그인하세요."
)
_cleaned = False


def _errors(*names: str) -> tuple[type[BaseException], ...]:
    """SDK exception classes by name; names a given SDK release lacks are skipped."""
    return tuple(c for c in (getattr(anthropic, n, None) for n in names) if isinstance(c, type))


_AUTH_ERRORS = _errors("CredentialsError", "AuthenticationError", "PermissionDeniedError")
_QUOTA_ERRORS = _errors("RateLimitError", "PaymentRequiredError", "EnforcedSpendLimitReachedError",
                        "ContractSpendLimitReachedError", "LinkedOrganizationSpendLimitReachedError",
                        "LinkedOrganizationBillingUnavailableError", "OrganizationOnHoldError")
_TOO_LARGE_ERRORS = _errors("RequestTooLargeError", "ContentTooLargeError")


def api_key() -> str | None:
    configured = settings().claude_api_key
    if configured:
        return configured.strip()
    path = secrets_dir() / KEY_FILE
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8-sig").strip().strip("\"'")
    return text or None


def api_schema(schema: dict) -> dict:
    """The schema as structured outputs accept it: unsupported keywords removed."""
    def clean(node: Any) -> Any:
        if isinstance(node, dict):
            return {k: clean(v) for k, v in node.items() if k not in _UNSUPPORTED}
        if isinstance(node, list):
            return [clean(v) for v in node]
        return node

    return clean(copy.deepcopy(schema))


def cost_usd(model: str, spent: dict, cache_write: int = 0) -> float | None:
    price = PRICES.get(model)
    if price is None:
        return None
    fresh = spent["input"] - spent["cached"] - cache_write
    return (fresh * price[0] + cache_write * price[0] * 1.25 + spent["cached"] * price[2]
            + spent["output"] * price[1]) / 1_000_000


_IMAGE_TYPES = {b"\xff\xd8\xff": "image/jpeg", b"\x89PNG": "image/png", b"GIF8": "image/gif"}


def image_block(path: Path) -> dict:
    """A base64 image content block; the media type from the file's first bytes."""
    data = path.read_bytes()
    media = next((m for magic, m in _IMAGE_TYPES.items() if data.startswith(magic)), None)
    if media is None and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        media = "image/webp"
    if media is None:
        raise LLMError(f"그림 형식을 알 수 없습니다: {path.name}")
    return {"type": "image", "source": {"type": "base64", "media_type": media,
                                        "data": base64.standard_b64encode(data).decode("ascii")}}


def _answer_text(message: Any) -> str | None:
    """Text of the final answer: the text blocks after the last fallback switch."""
    blocks = list(getattr(message, "content", None) or [])
    last_switch = max((i for i, b in enumerate(blocks) if getattr(b, "type", None) == "fallback"), default=-1)
    texts = [b.text for b in blocks[last_switch + 1:] if getattr(b, "type", None) == "text"]
    return "".join(texts) if texts else None


def _json_of(text: str | None) -> Any:
    """The JSON value of an answer. Without structured outputs a model may wrap it in a code block
    or a line before it, so the outermost {...} is tried when the whole text does not parse."""
    if text is None:
        return None
    try:
        return json.loads(text)
    except ValueError:
        pass
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        return json.loads(text[start:end + 1])
    except ValueError:
        return None


def _spent(message: Any) -> tuple[dict, int]:
    u = getattr(message, "usage", None)
    if u is None:
        return {"input": 0, "cached": 0, "output": 0, "reasoning": 0}, 0
    read = int(getattr(u, "cache_read_input_tokens", 0) or 0)
    write = int(getattr(u, "cache_creation_input_tokens", 0) or 0)
    sent = int(getattr(u, "input_tokens", 0) or 0) + read + write
    return {"input": sent, "cached": read, "output": int(getattr(u, "output_tokens", 0) or 0), "reasoning": 0}, write


class ClaudeApiProvider:
    def __init__(self, client: Any = None):
        self._client = client

    def _get_client(self) -> Any:
        if self._client is None:
            key = api_key()
            try:
                self._client = (anthropic.Anthropic(api_key=key, max_retries=MAX_RETRIES) if key
                                else anthropic.Anthropic(max_retries=MAX_RETRIES))
            except _AUTH_ERRORS as exc:
                raise LLMError(_NO_KEY_MESSAGE) from exc
        return self._client

    def _request(self, client: Any, model: str, params: dict) -> Any:
        if model in FALLBACK_MODELS:
            manager = client.beta.messages.stream(**params, betas=[FALLBACK_BETA], fallbacks="default")
        else:
            manager = client.messages.stream(**params)
        with manager as stream:
            if cancel.current() is None:
                return stream.get_final_message()
            # 멈추기 closes the stream from a watcher thread; reading it then fails here
            try:
                with cancel.on_cancel(stream.close):
                    for _event in stream:
                        cancel.check()
                    return stream.get_final_message()
            except Exception:
                cancel.check()
                raise

    def run(
        self,
        task: str,
        prompt: str,
        *,
        schema: dict,
        tier: Tier = "mid",
        files: dict[str, str] | None = None,
        timeout: int = 900,
        images: list[Path] | None = None,
    ) -> LLMResult:
        global _cleaned
        if tier not in ("fast", "mid", "smart"):
            raise ValueError(f"unknown tier {tier!r}")
        cfg = settings()
        model = getattr(cfg, f"claude_model_{tier}")
        effort = getattr(cfg, f"claude_effort_{tier}")
        client = self._get_client()

        if not _cleaned:
            _cleaned = True
            try:
                cleanup_workdirs()
            except OSError:
                log.warning("cleanup of old work folders failed")

        full_prompt = inline_files(prompt, files)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
        safe_task = re.sub(r"[^A-Za-z0-9_.-]", "_", task) or "task"
        workdir = work_dir() / f"{safe_task}-{stamp}-{secrets.token_hex(3)}"
        workdir.mkdir(parents=True, exist_ok=True)
        (workdir / "prompt.md").write_text(full_prompt, encoding="utf-8")
        log_path = workdir / "run.log"

        schema_key = json.dumps(schema, sort_keys=True, ensure_ascii=False)
        plain = schema_key in _PLAIN_SCHEMAS

        def request_params() -> dict:
            text = full_prompt
            output_config: dict[str, Any] = {"effort": effort}
            if plain:
                text += PLAIN_SCHEMA_NOTE.format(schema=json.dumps(schema, ensure_ascii=False, indent=1))
            else:
                output_config["format"] = {"type": "json_schema", "schema": api_schema(schema)}
            content: Any = text
            if images:  # pictures first, then the text that refers to them
                content = [*(image_block(Path(p)) for p in images), {"type": "text", "text": text}]
            return {"model": model, "max_tokens": MAX_TOKENS, "messages": [{"role": "user", "content": content}],
                    "output_config": output_config, "timeout": timeout}

        params = request_params()
        started = time.monotonic()
        reason = "no attempt was made"
        attempt = 0
        while attempt < 2:
            attempt += 1
            attempt_started = time.monotonic()
            try:
                cancel.check()
                message = self._request(client, model, params)
            except LLMCancelled:
                with open(log_path, "a", encoding="utf-8") as fh:
                    fh.write(f"=== attempt {attempt}: stopped by the member ===\n")
                raise
            except _AUTH_ERRORS as exc:
                raise LLMError(_NO_KEY_MESSAGE + f" ({type(exc).__name__})") from exc
            except _QUOTA_ERRORS as exc:
                raise LLMQuotaError(f"Claude API 사용 한도나 크레딧에 걸렸습니다 ({type(exc).__name__}). "
                                    "크레딧이 채워지거나 한도가 풀린 뒤 다시 실행하세요.") from exc
            except _TOO_LARGE_ERRORS as exc:
                raise LLMOutputError(f"입력이 너무 커서 Claude API가 받지 않았습니다 ({type(exc).__name__})") from exc
            except anthropic.BadRequestError as exc:
                said = str(getattr(exc, "message", "") or "")
                if _CREDIT_RE.search(said):
                    raise LLMQuotaError("Claude API 크레딧이 부족합니다. 크레딧이 채워진 뒤 다시 실행하세요.") from exc
                if not plain and _GRAMMAR_RE.search(said):
                    plain = True
                    _PLAIN_SCHEMAS.add(schema_key)
                    params = request_params()
                    with open(log_path, "a", encoding="utf-8") as fh:
                        fh.write(f"=== attempt {attempt}: schema too large for structured outputs, "
                                 "asking again with the schema in the prompt ===\n")
                    log.warning("claude %s: schema too large for structured outputs, schema goes in the prompt", task)
                    attempt -= 1
                    continue
                raise LLMError(f"Claude API가 요청을 거절했습니다: {str(getattr(exc, 'message', exc))[:300]}") from exc
            except anthropic.APITimeoutError as exc:
                raise LLMError(f"Claude API가 {timeout}초 안에 답하지 않아 중단했습니다.") from exc
            except anthropic.APIConnectionError as exc:
                raise LLMError("Claude API에 연결하지 못했습니다. 인터넷 연결을 확인하세요.") from exc
            except anthropic.APIStatusError as exc:
                raise LLMError(f"Claude API 오류입니다 (HTTP {exc.status_code}). 잠시 뒤 다시 실행하세요.") from exc
            except anthropic.AnthropicError as exc:
                raise LLMError(f"Claude API 호출에 실패했습니다 ({type(exc).__name__}).") from exc
            except TypeError as exc:
                if "authentication method" in str(exc):  # the SDK found no key and no sign-in
                    raise LLMError(_NO_KEY_MESSAGE) from exc
                raise

            spent, cache_write = _spent(message)
            served = str(getattr(message, "model", None) or model)
            stop = getattr(message, "stop_reason", None)
            data: dict | None = None
            if stop == "refusal":
                details = getattr(message, "stop_details", None)
                category = getattr(details, "category", None) if details is not None else None
                reason = f"모델이 이 입력에 답하지 않았습니다 (분류: {category or '미상'})"
            elif stop == "max_tokens":
                reason = f"답이 출력 한도({MAX_TOKENS:,} 토큰)를 넘어 잘렸습니다"
            else:
                parsed = _json_of(_answer_text(message))
                problem = _validate(schema, parsed) if isinstance(parsed, dict) else "not a JSON object"
                if problem is None:
                    data = parsed
                else:
                    reason = f"결과가 스키마와 맞지 않습니다 ({problem})"
            with open(log_path, "a", encoding="utf-8") as fh:
                fh.write(f"=== attempt {attempt}: model {served}, stop {stop}, usage {json.dumps(spent)}"
                         f", cache write {cache_write}, request {getattr(message, '_request_id', None)} ===\n")
            usage.record(task=task, tier=tier, model=served, ok=data is not None, usage=spent,
                         seconds=time.monotonic() - attempt_started, usd=cost_usd(served, spent, cache_write))
            if data is not None:
                return LLMResult(data=data, tier=tier, model=served, seconds=time.monotonic() - started,
                                 tokens=spent["input"] + spent["output"], workdir=workdir)
            log.warning("claude %s attempt %d failed: %s", task, attempt, reason)
            if stop in ("refusal", "max_tokens"):
                break  # the same request would end the same way
        raise LLMOutputError(f"Claude API 출력을 얻지 못했습니다: {reason}")
