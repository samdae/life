"""The model call of a trend. docs/impl/35-apps-stocks.md

One call (task stock_trend, on the main provider) writes the trend from the numbered sources only
(prompts/stock_trend.md, stock_trend.json), and code keeps only the references that exist.
"""

from __future__ import annotations

from life.core import config
from life.core.llm.provider import LLMProvider, load_schema, render_prompt

MOODS = ("좋아지는 중", "나빠지는 중", "엇갈림", "조용함")


def sources_text(sources: dict) -> str:
    """The numbered sources the prompt gets: S1.. (SNS), N1.. (news), C1.. (columns)."""
    lines = []
    for i, r in enumerate(sources.get("social") or [], 1):
        lines.append(f"[S{i}] ({r['source']}, {r['published_at']}) {r['title']}"
                     + (f" — {r['summary'][:200]}" if r.get("summary") else ""))
    for i, r in enumerate(sources.get("news") or [], 1):
        lines.append(f"[N{i}] ({r['source']}, {r['published_at']}) {r['title']}")
    for i, r in enumerate(sources.get("columns") or [], 1):
        lines.append(f"[C{i}] (메르 컬럼, {r['published_at']}) {r['title']}\n  요약: {r['summary']}\n"
                     f"  GANT 해석: {r['takeaway']}\n  다음에 볼 점: {r['watch']}")
    return "\n".join(lines) or "(모은 자료 없음)"


def _refs(sources: dict) -> set[str]:
    return ({f"S{i}" for i in range(1, len(sources.get("social") or []) + 1)}
            | {f"N{i}" for i in range(1, len(sources.get("news") or []) + 1)}
            | {f"C{i}" for i in range(1, len(sources.get("columns") or []) + 1)})


def clean_result(data: dict, sources: dict) -> dict:
    known = _refs(sources)
    points = []
    for p in data.get("points") or []:
        if isinstance(p, dict) and str(p.get("text") or "").strip():
            refs = [r for r in (p.get("refs") or []) if isinstance(r, str) and r.strip().upper() in known]
            points.append({"text": str(p["text"]).strip(), "refs": [r.strip().upper() for r in refs]})
    mood = data.get("mood") if data.get("mood") in MOODS else "엇갈림"
    return {"headline": str(data.get("headline") or "").strip(), "mood": mood,
            "summary": str(data.get("summary") or "").strip(), "points": points,
            "columns_view": str(data.get("columns_view") or "").strip(),
            "watch": [str(w).strip() for w in data.get("watch") or [] if str(w).strip()]}


def summarize(info: dict, sources: dict, provider: LLMProvider) -> dict:
    prompt = render_prompt("stock_trend", today=config.today_local().isoformat(), company=info["name"],
                           ticker=info.get("symbol") or info.get("ticker") or info["query"],
                           sources=sources_text(sources))
    data = provider.run("stock_trend", prompt, schema=load_schema("stock_trend"), tier="smart").data
    return clean_result(data, sources)
