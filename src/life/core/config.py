"""Paths, clock helpers and settings. See docs/impl/10-core.md section 1."""

from __future__ import annotations

import logging
import os
import tomllib
from dataclasses import dataclass, fields
from datetime import date, datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Seoul")


# --- paths -----------------------------------------------------------------------------------


def home() -> Path:
    """Root of all runtime data. Never inside the repository (it lives in OneDrive).

    Not under %LOCALAPPDATA%: a packaged app (the Claude desktop app, which starts the commands
    that set this up) gets its own private copy of AppData, so Task Scheduler and the owner's
    own shell would not see the folder at all.
    """
    env = os.environ.get("LIFE_HOME")
    if env:
        return Path(env)
    return Path.home() / ".life"


def _dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def data_dir() -> Path:
    return _dir(home() / "data")


def raw_dir() -> Path:
    return _dir(data_dir() / "raw")


def text_dir() -> Path:
    return _dir(data_dir() / "text")


def work_dir() -> Path:
    return _dir(home() / "work")


def logs_dir() -> Path:
    return _dir(home() / "logs")


def secrets_dir() -> Path:
    return _dir(home() / "secrets")


def policy_db_path() -> Path:
    return data_dir() / "policy.db"


def me_db_path() -> Path:
    """The family's database (it kept its first name when life became a family app)."""
    return data_dir() / "me.db"


def members_dir() -> Path:
    return _dir(data_dir() / "members")


def member_db_path(member_id: int) -> Path:
    """One family member's own database (docs/impl/10-core.md 2.1)."""
    return members_dir() / f"{int(member_id)}.db"


def data_path(rel: str) -> Path:
    """Resolve a raw_path or text_path value stored in the database."""
    return data_dir() / rel


# --- clock -----------------------------------------------------------------------------------


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def today_local() -> date:
    return datetime.now(TZ).date()


# --- logging ---------------------------------------------------------------------------------

_LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
_file_handlers: dict[str, tuple[Path, RotatingFileHandler]] = {}


def setup_logging(name: str = "life") -> None:
    """Log to stderr and to logs_dir()/life.log. Safe to call any number of times."""
    logger = logging.getLogger(name)
    target = logs_dir() / "life.log"
    known = _file_handlers.get(name)
    if known and known[0] == target:
        return
    formatter = logging.Formatter(_LOG_FORMAT)
    if known:
        # LIFE_HOME changed (tests do this): move the file handler, keep the stream handler.
        logger.removeHandler(known[1])
        known[1].close()
    else:
        logger.setLevel(logging.INFO)
        logger.propagate = False
        stream = logging.StreamHandler()
        stream.setFormatter(formatter)
        logger.addHandler(stream)
    handler = RotatingFileHandler(target, maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(formatter)
    logger.addHandler(handler)
    _file_handlers[name] = (target, handler)


# --- settings --------------------------------------------------------------------------------


@dataclass(frozen=True)
class Settings:
    port: int = 8054
    public_url: str | None = None  # e.g. 'https://life.example.com'
    # 1 = the tunnel passes only requests that went through Cloudflare Access
    # (originRequest.access.required). A short password is then allowed (web/auth.py).
    behind_access: int = 0
    # 'fake' in tests. Otherwise only the default of 설정 > AI 모델 before it is first saved
    # (<home>/models.json): this provider takes every call ('codex' | 'claude' | 'gemini').
    llm_provider: str = "codex"
    # Tasks that start on Claude when it is on, e.g. "build,build_screen" (the app builder on Opus).
    # A TOML list works too.
    claude_tasks: str = ""
    codex_exe: str | None = None
    agy_exe: str | None = None  # Antigravity CLI (Gemini); otherwise PATH, then LOCALAPPDATA/agy/bin
    # Claude API key: claude_api_key, else secrets/anthropic.key, else ANTHROPIC_API_KEY or an
    # `ant auth login` profile. The models of each grade are in models.json (core/llm/models.py).
    claude_api_key: str | None = None
    max_llm_calls_per_run: int = 40
    max_llm_tokens_per_day: int = 400000  # input + output tokens of all model runs in a day; 0 = no cap
    codex_lean: int = 1  # 1 = run Codex with its built-in agent instructions and tools turned off
    section_chars: int = 24000
    judge_batch: int = 12  # items per judge call at most
    judge_batch_chars: int = 30000  # source text per judge call at most
    triage_batch: int = 40  # catalog items per triage call
    judge_source_chars: int = 4000  # source text per item in a judge call
    extract_min_score: int = 2  # news posts that mention fewer of the owner's words wait
    data_go_kr_key: str | None = None  # 공공데이터포털 key; otherwise secrets/data_go_kr.key
    max_open_questions: int = 7  # questions waiting for an answer at one time
    catalog_question_min: int = 10  # a value this many catalog services wait on is asked first
    ask_items: int = 8  # items given to an ask call besides the focus item
    ask_source_chars: int = 3000  # source text per item in an ask call
    classify_batch: int = 25  # items per classify call (pipeline/classify.py)
    chat_context_turns: int = 6  # earlier chat turns given to a chat call
    wallet_notice_days: int = 7  # a benefit in use that ends within this many days is announced
    fetch_delay_sec: float = 2.0
    urgent_days: int = 14
    remind_hour: int = 8  # app reminders go out once a day from this hour (local time) until 22:00
    weekly_weekday: int = 0  # the day of the weekly look at the projects (0 = Monday)
    # 주식칼럼 app (life/apps/stocks): GANT v4's public reads on this PC (컬럼인사이트), and the
    # last30days engine; empty = ~/.codex/skills/last30days/scripts/last30days.py
    gant_url: str = "http://127.0.0.1:8035"
    last30days_script: str | None = None
    stock_trend_seconds: int = 240  # how long the SNS collection of a ticker may take
    # Where an app's code runs (tools/appkit/containers.py): 'auto' = a container when the Docker engine
    # answers and life serves its app API, else a process of life's own; 'container'; 'process'.
    app_runtime: str = "auto"
    app_memory: str = "1g"  # an app container's memory cap (docker --memory)
    app_cpus: str = "1"  # its CPU cap (docker --cpus)
    # Who makes and changes apps (assistant/builder): 'auto' = Claude Code in a container when it can
    # (a sign-in, the Docker engine, the image), else the classic builder; 'claude'; 'classic'.
    app_builder: str = "auto"
    app_builder_model: str = "opus"  # Claude Code's model for it (an alias or a model id)


# Field name -> annotation string ('int', 'float', 'str' or 'str | None').
_FIELD_TYPES: dict[str, str] = {f.name: str(f.type) for f in fields(Settings)}


def _coerce(name: str, raw: object, origin: str) -> object:
    kind = _FIELD_TYPES[name]
    try:
        if kind == "int":
            if isinstance(raw, bool):
                raise ValueError("a boolean is not a number")
            return int(raw)  # type: ignore[call-overload]
        if kind == "float":
            if isinstance(raw, bool):
                raise ValueError("a boolean is not a number")
            return float(raw)  # type: ignore[arg-type]
        if kind == "str | None":
            return None if raw is None or raw == "" else str(raw)
        if isinstance(raw, list):  # claude_tasks = ["build", "build_screen"]
            return ",".join(str(v) for v in raw)
        return str(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"invalid setting {name}={raw!r} from {origin}: {exc}") from exc


def settings() -> Settings:
    """Defaults, then home()/life.toml, then LIFE_<NAME> environment variables.

    Re-read on every call so that tests can change the environment freely.
    """
    values: dict[str, object] = {}
    path = home() / "life.toml"
    if path.is_file():
        # utf-8-sig: a file saved by Windows tools may start with a BOM.
        loaded = tomllib.loads(path.read_bytes().decode("utf-8-sig"))
        unknown = sorted(set(loaded) - set(_FIELD_TYPES))
        if unknown:
            raise ValueError(f"unknown keys in {path}: {', '.join(unknown)}")
        for key, raw in loaded.items():
            values[key] = _coerce(key, raw, str(path))
    for key in _FIELD_TYPES:
        env_name = f"LIFE_{key.upper()}"
        raw_env = os.environ.get(env_name)
        if raw_env is not None:
            values[key] = _coerce(key, raw_env, env_name)
    return Settings(**values)  # type: ignore[arg-type]
