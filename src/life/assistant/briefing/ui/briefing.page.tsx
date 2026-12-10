/* The master briefing (/briefing): what is coming in every app first, then one part per app — the
   built-in apps and then the apps the owner made. Each part is the app's report (report.tsx) and links
   into its app for the whole of it. docs/impl/40-assistant-briefing.md */
import { ProfileGate } from "../../../core/profile/ui/gate";
import { kdate, todayIso as todayOf, weekday } from "../../../core/web/ui/fmt";
import { definePage } from "../../../core/web/ui/page";
import { ComingList } from "./coming";
import { Banners, NudgeNotice, ReportCard, ReportSection } from "./report";

function Briefing({ data }: { data: any }) {
  const reports: any[] = data.reports;
  return (
    <>
      <header className="page-head head-row">
        <div>
          <p className="eyebrow">{kdate(todayOf())} {weekday()}요일 · 모든 앱에서 모았어요</p>
          <h1>브리핑</h1>
        </div>
        <a className="glass-btn" href="/profile" aria-label="내 정보">
          <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden="true"><circle cx="12" cy="8" r="4" /><path d="M4 21c1.6-4 4.8-6 8-6s6.4 2 8 6" /></svg>
        </a>
      </header>
      <div className="pills">
        <a className="pill pill-warn" href="#today">할 일 {data.counts.todo}</a>
        {reports.map((r) => r.tiles.map((t: any, i: number) => i === 0 ? (
          <a key={`${r.app.key}-${i}`} className={`pill pill-${t.tone || "ok"}`} href={`#${r.app.key}`}>{t.label} {t.value}</a>
        ) : t.value ? (
          <a key={`${r.app.key}-${i}`} className={`pill pill-${t.tone || "blue"}`} href={t.url || r.app.url}>{t.label} {t.value}</a>
        ) : null))}
      </div>
      <NudgeNotice nudge={data.nudge} />
      <ProfileGate empty={data.profile_empty} share={data.share} />
      <Banners banners={data.banners} />
      <section className="card" id="today" aria-labelledby="h-today">
        <h2 id="h-today">다가오는 일{data.coming.length > 0 && <> <span className="count">{data.coming.length}</span></>}</h2>
        {data.coming.length ? <ComingList rows={data.coming} /> : <p className="card-why">가까운 날짜에 할 일이 없어요.</p>}
        <p className="hint">앱의 일정과 혜택 신청 기한을 날짜순으로 모았어요. ✓를 누르면 여기서 숨겨요. "○○ 끝났어"라고 채팅하면 완료로 바꿀 수 있어요.</p>
      </section>
      {reports.map((r) => <ReportSection key={r.app.key} r={r} top={data.top} />)}
      <section id="apps" aria-labelledby="h-apps">
        <h2 id="h-apps">내 앱</h2>
        {data.made.length ? (
          <div className="app-cards">{data.made.map((r: any) => <ReportCard key={r.app.key} r={r} top={data.top} />)}</div>
        ) : (
          <p className="note">아직 만든 앱이 없어요. 채팅에서 "결혼 준비 앱 만들어줘"처럼 말하면 생기고, 여기에 앱마다 요약이 보여요.</p>
        )}
      </section>
    </>
  );
}



definePage("briefing", Briefing);
