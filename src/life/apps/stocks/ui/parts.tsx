/* 주식칼럼's pieces: its frame (the app on top, then 컬럼 / 티커 tabs in a glass sheet; a detail page's
   arrow goes back to the list it came from), the line icons GANT's column viewer uses, the mood badge
   of a trend, and deleting a trend (a running one stops before its model call). */
import type { ReactNode } from "react";
import { Badge } from "../../../core/web/ui/badge";
import { api, confirm, go, refresh } from "../../../core/web/ui/life";
import { messageOf, useBusy } from "../../../core/web/ui/page";
import { useState } from "react";

const TABS: [string, string, string][] = [["columns", "/stocks", "컬럼"], ["ticker", "/stocks/ticker", "티커"]];

export function StocksFrame({ frame, children }: { frame: any; children: ReactNode }) {
  const app = frame.app;
  return (
    <>
      <header className={`sys-head accent-${app.color}`}>
        <a className="appbar-back" href={frame.back || "/apps"} aria-label={frame.back ? "목록으로" : "홈으로"}>
          <svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M15 5l-7 7 7 7" /></svg>
        </a>
        <p className="sys-title"><span className="appbar-icon" aria-hidden="true">{app.icon}</span>{app.name}</p>
      </header>
      <div className="sheet">
        <nav className={`subtabs accent-${app.color}`} aria-label={`${app.name} 메뉴`}>
          {TABS.map(([key, href, label]) => (
            <a key={key} href={href} className={`subtab${frame.tab === key ? " is-active" : ""}`} aria-current={frame.tab === key ? "page" : undefined}>{label}</a>
          ))}
        </nav>
        <div className={`app-basic accent-${app.color}`}>{children}</div>
      </div>
    </>
  );
}

const ICONS: Record<string, ReactNode> = {
  search: <><circle cx="11" cy="11" r="6.5" /><path d="M16 16l4 4" /></>,
  chevron: <path d="M9 6l6 6-6 6" />,
  arrow: <path d="M5 12h14M13 6l6 6-6 6" />,
  back: <path d="M15 5l-7 7 7 7" />,
  close: <path d="M6 6l12 12M18 6L6 18" />,
  columns: <path d="M4 5h6.5v14H4zM13.5 5H20v14h-6.5z" />,
};

export function Icon({ name, size = 16 }: { name: string; size?: number }) {
  return (
    <svg className="col-icon" viewBox="0 0 24 24" width={size} height={size} fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{ICONS[name]}</svg>
  );
}

const MOOD_TONE: Record<string, string> = { "좋아지는 중": "ok", "나빠지는 중": "danger", "엇갈림": "warn", "조용함": "gray" };

export function MoodBadge({ mood }: { mood: string }) {
  return <Badge text={mood} kind={MOOD_TONE[mood] || "gray"} />;
}

export const waiting = (t: any) => t.status === "queued" || t.status === "running";

/* 찾아본 종목 지우기: asks first, then from the trend's own page to the list (`after`), else the list
   drawn again. The page is left or drawn again once the button is free. */
export function useTrendDelete() {
  const [busy, run] = useBusy();
  const [error, setError] = useState("");
  async function remove(t: any, after?: string) {
    const name = t.name || t.query;
    const ok = await confirm(`‘${name}’ 동향을 지울까요? 되돌릴 수 없어요.` +
      (waiting(t) ? "\n아직 정리 중이라 지우면 정리도 멈춰요." : ""),
      { title: "찾아본 종목 지우기", ok: "지우기", cancel: "취소", danger: true });
    if (!ok) return;
    setError("");
    let deleted = false;
    await run(`delete-${t.id}`, async () => {
      try {
        await api("POST", `/api/stocks/trends/${encodeURIComponent(t.id)}/delete`);
        deleted = true;
      } catch (e) {
        setError(messageOf(e));
      }
    });
    if (!deleted) return;
    if (after) go(after);
    else refresh();
  }
  return { busy, error, remove };
}
