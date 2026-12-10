/* An app's report (life.core.report.Report.data) as the home and the briefing draw it: the same for
   every app, built in or made by a member. These parts are the only place a report becomes markup. */
import { Badge } from "../../../core/web/ui/badge";
import { dday, kdate } from "../../../core/web/ui/fmt";

/* one row notice: what, a line under it (its body, its due day), a word at the end */
export function NoticeRow({ n }: { n: any }) {
  const bits: string[] = [];
  if (n.body) bits.push(n.body);
  if (n.due) bits.push(`${kdate(n.due)}까지 ${dday(n.due)}`);
  return (
    <li className="drow"><a href={n.url}>
      <span className="drow-text"><span className="drow-main">{n.title}</span>{bits.length > 0 && <span className="drow-sub">{bits.join(" · ")}</span>}</span>
      <span className="drow-end">{n.badge && <Badge text={n.badge} kind={n.tone || "gray"} />}</span></a></li>
  );
}

/* the inside of an app's part: its note, how far it is, its numbers, what is next, the marked lines,
   the first rows (or what to say without any), the small print */
export function ReportBody({ r, top = 3 }: { r: any; top?: number }) {
  const bits: string[] = [];
  if (r.next) bits.push(`다음: ${r.next.title} ${dday(r.next.date)}`);
  for (const s of r.summary || []) bits.push(s);
  return (
    <>
      {r.note && <p className="note">{r.note}</p>}
      {r.progress && (
        <p className="hub-progress"><progress value={r.progress.done} max={r.progress.total} /> {r.progress.label || "완료"} {r.progress.done}/{r.progress.total}</p>
      )}
      {r.facts.length > 0 && (
        <p className="brief-summary">{r.facts.map((t: any, i: number) => <span key={i}>{t.label} <strong>{t.value}</strong></span>)}</p>
      )}
      {bits.length > 0 && <p className="list-sub">{bits.join(" · ")}</p>}
      {r.callouts.map((n: any, i: number) => (
        <a key={i} className="notice notice-link" href={n.url}><strong>{n.title}</strong>{n.body && ` ${n.body}`}</a>
      ))}
      {r.rows.length > 0 ? (
        <ul className="rows">{r.rows.slice(0, top).map((n: any, i: number) => <NoticeRow key={i} n={n} />)}</ul>
      ) : r.empty ? <p className="card-why">{r.empty}</p> : null}
      {r.notes.map((n: any, i: number) => <p key={i} className="note">{n.url ? <a href={n.url}>{n.title}</a> : n.title}</p>)}
    </>
  );
}

/* a built-in app's part of the briefing: a whole card, with the way into the app */
export function ReportSection({ r, top = 3 }: { r: any; top?: number }) {
  const app = r.app;
  return (
    <section className={`card accent-${app.color}`} id={app.key} aria-labelledby={`h-${app.key}`}>
      <div className="card-head">
        <h2 id={`h-${app.key}`}><a href={app.url}><span aria-hidden="true">{app.icon}</span> {app.name}</a>{r.count ? <> <span className="count">{r.count}</span></> : null}</h2>
      </div>
      <ReportBody r={r} top={top} />
      <a className="card-link" href={app.url}>{app.name} 열기{r.rows.length > top ? ` · ${r.rows.length - top}건 더` : ""} <span aria-hidden="true">›</span></a>
    </section>
  );
}

/* the part of an app a member made: a small card among the others (내 앱) */
export function ReportCard({ r, top = 3 }: { r: any; top?: number }) {
  const app = r.app;
  return (
    <section className={`card app-card accent-${app.color}`} aria-labelledby={`h-${app.key}`}>
      <h3 id={`h-${app.key}`}><a href={app.url}><span aria-hidden="true">{app.icon}</span> {app.name}</a></h3>
      <ReportBody r={r} top={top} />
    </section>
  );
}

/* an app's headline number as a widget of the home */
export function ReportWidget({ app, t }: { app: any; t: any }) {
  return (
    <a className={`widget accent-${app.color}`} href={t.url || app.url}>
      <span className="widget-icon" aria-hidden="true">{app.icon}</span>
      <span>
        <span className="widget-num">{t.value}</span>
        <span className="widget-label">{t.label}</span>
        {t.sub && <span className="widget-sub">{t.sub}</span>}
      </span>
    </a>
  );
}

/* what an app says on top of the home and the briefing (a notice of style "banner") */
export function Banners({ banners }: { banners: any[] }) {
  return (
    <>
      {banners.map((n, i) => (
        <div key={i} className="banner" data-banner={n.kind}>
          <p>{n.url ? <a href={n.url}>{n.title}</a> : n.title}</p>
        </div>
      ))}
    </>
  );
}

/* the assistant's unseen message, on top of the home and the briefing */
export function NudgeNotice({ nudge }: { nudge: any }) {
  if (!nudge) return null;
  return (
    <a className="card nudge-notice" href={`/chat#nudge-${nudge.id}`} data-nudge-notice="">
      <span className="nudge-notice-icon" aria-hidden="true">✨</span>
      <span className="nudge-notice-text"><strong>비서</strong> · {nudge.intro}</span>
      <span className="meta-text" aria-hidden="true">›</span>
    </a>
  );
}
