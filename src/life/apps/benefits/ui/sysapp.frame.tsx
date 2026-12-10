/* 정부 혜택's frame: its name and numbers on top, then its pages in a glass sheet under its own tabs
   (its own pages and 물어보기, which stands under them). An item page (back) skips the numbers.
   The server's data: apps/benefits/views.frame_data. */
import { defineFrame, type FrameProps } from "../../../core/web/ui/frame";

const TABS: [string, string, string][] = [
  ["home", "/benefits", "혜택"], ["wallet", "/wallet", "내 혜택"], ["questions", "/questions", "질문"],
  ["ask", "/ask", "물어보기"], ["filtered", "/filtered", "걸러낸 것"],
];

export function SysApp({ frame, children }: FrameProps) {
  const app = frame.app;
  return (
    <>
      <header className={`sys-head accent-${app.color}`}>
        <a className="appbar-back" href={frame.back || "/apps"} aria-label={frame.back ? "혜택 목록으로" : "홈으로"}>
          <svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M15 5l-7 7 7 7" /></svg>
        </a>
        <p className="sys-title"><span className="appbar-icon" aria-hidden="true">{app.icon}</span>{app.name}</p>
      </header>
      {!frame.back && (
        <nav className="stat-tiles" aria-label={`${app.name} 요약`}>
          <a className="stat stat-warn" href="/benefits"><strong>{frame.counts.benefits}</strong><span>확인할 혜택</span></a>
          <a className="stat stat-ok" href="/wallet"><strong>{frame.counts.using}</strong><span>쓰고 있는 혜택</span></a>
          <a className="stat stat-blue" href="/questions"><strong>{frame.questions}</strong><span>기다리는 질문</span></a>
        </nav>
      )}
      <div className="sheet">
        <nav className={`subtabs accent-${app.color}`} aria-label={`${app.name} 메뉴`}>
          {TABS.map(([key, href, label]) => (
            <a key={key} href={href} className={`subtab${frame.tab === key ? " is-active" : ""}`} aria-current={frame.tab === key ? "page" : undefined}>
              {label}{key === "questions" && frame.questions ? <> <span className="count">{frame.questions}</span></> : null}
            </a>
          ))}
        </nav>
        <div className={`app-basic accent-${app.color}`}>{children}</div>
      </div>
    </>
  );
}

defineFrame("sysapp", SysApp);
