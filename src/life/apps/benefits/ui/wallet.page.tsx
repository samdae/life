/* 내 혜택 (/wallet): the benefits in use, flagged ones (ended, ending soon, no longer applicable) first. */
import { Badge } from "../../../core/web/ui/badge";
import { dday, ddayClass, kdate } from "../../../core/web/ui/fmt";
import { Framed } from "../../../core/web/ui/frame";
import { BusyButton, ErrorLine, definePage } from "../../../core/web/ui/page";
import { Handled, InUseBadges, liveUnlessMarked, useMarking } from "./parts";

function InUse({ c, consts }: { c: any; consts: any }) {
  const marking = useMarking(c.item.id, true);
  const attrs = { "data-entry": "", "data-item-id": c.item.id, "data-key": `benefit-${c.item.id}` };
  if (marking.note !== null) return <Handled marking={marking} className="card" attrs={attrs} />;
  return (
    <article className="card" {...attrs}>
      <h3 className="card-title"><a href={`/items/${c.item.id}`}>{c.item.title}</a></h3>
      <div className="meta">
        <InUseBadges c={c} />
        {consts.use_badges[c.use.pattern] && <Badge text={consts.use_badges[c.use.pattern]} kind="green" />}
      </div>
      {c.use.how && <p className="card-use"><strong>쓸 때</strong> {c.use.how}</p>}
      <p className="kv"><span>기간</span>{" "}
        {c.until ? <>{kdate(c.until)}까지 {!c.ended && <strong className={ddayClass(c.until)}>{dday(c.until)}</strong>}</>
          : c.use.until_text ? c.use.until_text
            : <>정해지지 않음 <a href={`/items/${c.item.id}`}>기간 넣기</a></>}</p>
      <div className="actions">
        <BusyButton className="btn" data-set-state="done" data-note="ended" busy={marking.busy === "done"}
          onClick={() => marking.mark({ state: "done", noteKey: "ended" }, "done")}>끝났어요</BusyButton>
      </div>
      <ErrorLine text={marking.error} />
    </article>
  );
}

function Wallet({ data }: { data: any }) {
  return (
    <Framed frame={data.frame} plain={(body) => body}>
      <header className="page-head">
        <h1>내 혜택</h1>
        <p className="sub">쓰는 중이거나 받는 중인 혜택이에요. 끝나기 {data.notice_days}일 전에 알려드려요.</p>
      </header>
      {!data.count && (
        <section className="empty">
          <h2>아직 없어요</h2>
          <p>혜택 목록에서 "쓰는 중"이나 "받는 중"을 누르면 여기로 모여요.</p>
          <a className="btn" href="/benefits">혜택 보기</a>
        </section>
      )}
      {data.groups.map((g: any, i: number) => (
        <section key={g.name} className="section" aria-labelledby={`wg-${i + 1}`} data-key={`wallet-group-${g.name}`}>
          <h2 id={`wg-${i + 1}`}>{g.name} <span className="count">{g.rows.length}</span></h2>
          {g.rows.map((c: any) => <InUse key={c.item.id} c={c} consts={data.consts} />)}
        </section>
      ))}
    </Framed>
  );
}

definePage("wallet", Wallet, { live: liveUnlessMarked });
