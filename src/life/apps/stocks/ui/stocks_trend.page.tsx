/* One trend (/stocks/ticker/<id>): while it is being made its step is shown (polled, wait.ts: the page
   is drawn again when it has ended); then the mood, what it rests on with links to the sources
   (C columns, N news, S SNS) and what to watch. The server's data: routes.stocks_trend. */
import { useEffect, useState } from "react";
import { kdate, kdatetime, safeUrl, truncate } from "../../../core/web/ui/fmt";
import { BusyButton, definePage, has } from "../../../core/web/ui/page";
import { useWaiting } from "../../../core/web/ui/wait";
import { MoodBadge, StocksFrame, useTrendDelete, waiting } from "./parts";

const SOURCE_LABEL: Record<string, string> = {
  stocktwits: "StockTwits", polymarket: "Polymarket", hackernews: "Hacker News", grounding: "웹", reddit: "Reddit",
  x: "X", youtube: "YouTube",
};

function Result({ r }: { r: any }) {
  return (
    <section className="card" aria-labelledby="trend-head">
      <div className="meta"><MoodBadge mood={r.mood} /></div>
      <h2 id="trend-head" className="card-title">{r.headline}</h2>
      <p className="answer prewrap">{r.summary}</p>
      {has(r.points) && (
        <>
          <h3 className="small-head">근거</h3>
          <ul className="plain stocks-points">
            {r.points.map((p: any, i: number) => (
              <li key={i}>{p.text}{has(p.refs) && <span className="stocks-refs">{p.refs.map((ref: string) => <a key={ref} className="stocks-ref" href={`#src-${ref}`}>{ref}</a>)}</span>}</li>
            ))}
          </ul>
        </>
      )}
      {r.columns_view && <><h3 className="small-head">메르 컬럼에서 본 시각</h3><p className="prewrap">{r.columns_view}</p></>}
      {has(r.watch) && <><h3 className="small-head">앞으로 볼 점</h3><ul className="plain">{r.watch.map((w: string, i: number) => <li key={i}>{w}</li>)}</ul></>}
      <p className="hint">모은 자료만으로 정리했어요. 투자 권유가 아니에요.</p>
    </section>
  );
}

function Sources({ id, title, mark, rows, children }: { id: string; title: string; mark: string; rows: any[]; children: (row: any) => any }) {
  if (!has(rows)) return null;
  return (
    <section className="section" aria-labelledby={id}>
      <h2 id={id}>{title} <span className="count">{rows.length}</span></h2>
      <div className="card"><ul className="plain stocks-sources">
        {rows.map((row, i) => (
          <li key={i} id={`src-${mark}${i + 1}`}><span className="num">{mark}{i + 1}</span>{children(row)}</li>
        ))}
      </ul></div>
    </section>
  );
}

function Trend({ data }: { data: any }) {
  const t = data.t;
  const r = t.result;
  const src = t.sources || {};
  const name = t.name || t.query;
  const del = useTrendDelete();
  const [progress, setProgress] = useState<string | null>(null);
  useEffect(() => setProgress(null), [t.id]);
  useWaiting(waiting(t) ? [{ key: String(t.id), url: `/api/stocks/trends/${encodeURIComponent(t.id)}` }] : [],
    (_w, row) => { if (row.progress) setProgress(row.progress); });
  return (
    <StocksFrame frame={data.frame}>
      <header className="page-head">
        <h1>{name}{t.symbol && <> <span className="count">{t.symbol}</span></>}</h1>
        <p className="sub">{kdatetime(t.created_at)}에 찾음{t.query !== name ? ` · ‘${t.query}’로 찾았어요` : ""}</p>
      </header>

      <div data-trend="" data-trend-id={t.id} data-status={t.status}>
        {waiting(t) ? (
          <section className="card">
            <p className="card-why waiting" role="status" data-progress="">{progress || t.progress || "기다리는 중이에요"}</p>
            <p className="hint">이 화면을 닫아도 계속 정리해요. 끝나면 ‘찾아본 종목’에서 볼 수 있어요.</p>
          </section>
        ) : t.status === "error" ? <p className="error-box" role="alert">{t.error || "동향을 정리하지 못했어요."}</p>
          : r ? <Result r={r} /> : null}
      </div>

      {(src.notes || []).map((n: string, i: number) => <p key={i} className="note">{n}</p>)}

      <Sources id="src-columns" title="관련 컬럼" mark="C" rows={src.columns}>{(c) => (
        <>
          <a href={`/stocks/columns/${c.post_id}?back=/stocks/ticker/${t.id}`}>{c.title}</a>
          <span className="meta-text"> · {kdate(c.published_at)}</span>
          {c.takeaway && <><br /><span className="meta-text">{truncate(c.takeaway, 160)}</span></>}
        </>
      )}</Sources>

      <Sources id="src-news" title="뉴스" mark="N" rows={src.news}>{(n) => (
        <>
          <a href={safeUrl(n.url)} target="_blank" rel="noopener noreferrer">{n.title}</a>
          <span className="meta-text"> · {n.source ? `${n.source} · ` : ""}{kdate(n.published_at)}</span>
        </>
      )}</Sources>

      <Sources id="src-social" title="SNS" mark="S" rows={src.social}>{(s) => (
        <>
          {s.url ? <a href={safeUrl(s.url)} target="_blank" rel="noopener noreferrer">{truncate(s.title, 140)}</a> : truncate(s.title, 140)}
          <span className="meta-text"> · {SOURCE_LABEL[s.source] || s.source}{s.published_at ? ` · ${kdate(s.published_at)}` : ""}</span>
        </>
      )}</Sources>

      <div className="actions stocks-trend-actions">
        <BusyButton className="btn btn-quiet" busy={del.busy === `delete-${t.id}`} busyLabel="지우는 중…"
          data-trend-delete={t.id} data-trend-name={name} onClick={() => del.remove(t, "/stocks/ticker")}>이 동향 지우기</BusyButton>
      </div>
      <p className="error" role="alert" data-trend-delete-error="" hidden={!del.error}>{del.error}</p>
    </StocksFrame>
  );
}

definePage("stocks_trend", Trend, { live: false });
