/* 정부 혜택 (/benefits): the benefits briefing as tiers (how useful) holding categories (what about), the
   benefits in use on top. A category shows its first few cards and folds the rest; 참고 is folded as a
   whole. docs/impl/30-apps-benefits.md */
import { Fragment } from "react";
import { ProfileGate } from "../../../core/profile/ui/gate";
import { ddayClass, kdate, kdatetime } from "../../../core/web/ui/fmt";
import { Framed } from "../../../core/web/ui/frame";
import { definePage, has } from "../../../core/web/ui/page";
import { EntryCard, InUseBadges, PendingBanner, liveUnlessMarked } from "./parts";

const SHOWN = 5;

function Group({ g, consts }: { g: any; consts: any }) {
  if (g.folded) {
    return (
      <section className="section section-reference" aria-labelledby={`grp-${g.id}`} data-key={`tier-${g.id}`}>
        <details className="fold">
          <summary id={`grp-${g.id}`}>{g.title} {g.count}건 {g.hint && <span className="hint">{g.hint}</span>}</summary>
          {g.categories.map((c: any) => (
            <Fragment key={c.name}>
              <h3 className="cat-head">{c.name} <span className="count">{c.entries.length}</span></h3>
              {c.entries.map((e: any) => <EntryCard key={e.item_id} e={e} consts={consts} level={4} />)}
            </Fragment>
          ))}
        </details>
      </section>
    );
  }
  return (
    <section className={`section tier tier-${g.id}`} aria-labelledby={`grp-${g.id}`} data-key={`tier-${g.id}`}>
      <h2 id={`grp-${g.id}`}>{g.title} <span className="count">{g.count}</span></h2>
      {g.hint && <p className="hint">{g.hint}</p>}
      {g.categories.map((c: any) => (
        <Fragment key={c.name}>
          <h3 className="cat-head">{c.name} <span className="count">{c.entries.length}</span></h3>
          {c.entries.slice(0, SHOWN).map((e: any) => <EntryCard key={e.item_id} e={e} consts={consts} level={4} />)}
          {c.entries.length > SHOWN && (
            <details className="fold" data-more="">
              <summary>{c.name} {c.entries.length - SHOWN}건 더 보기</summary>
              {c.entries.slice(SHOWN).map((e: any) => <EntryCard key={e.item_id} e={e} consts={consts} level={4} />)}
            </details>
          )}
        </Fragment>
      ))}
    </section>
  );
}

function Benefits({ data }: { data: any }) {
  const view = data.view;
  const wallet: any[] = data.wallet;
  const s = view ? view.summary : null;
  return (
    <Framed frame={data.frame} plain={(body) => body}>
      <header className="page-head">
        <h1>{view ? view.briefing.title : "혜택 브리핑"}</h1>
        {view && <p className="sub">{view.generated_at ? kdatetime(view.generated_at) : kdatetime(view.briefing.created_at)}에 만들었어요</p>}
      </header>
      <ProfileGate empty={data.profile_empty} share={data.share} />
      <PendingBanner count={data.pending} />
      {data.note && <p className="note">{data.note}</p>}
      {wallet.length > 0 && (
        <section className="card wallet-mini" aria-labelledby="wallet-head">
          <h2 id="wallet-head" className="card-title"><a href="/wallet">내 혜택</a> <span className="count">{wallet.length}</span></h2>
          <ul className="plain">
            {wallet.slice(0, 5).map((c) => (
              <li key={c.item.id} data-key={`wallet-${c.item.id}`}><a href={`/items/${c.item.id}`}>{c.item.title}</a>
                {" "}<InUseBadges c={c} />
                {c.until && !c.ended && <> <span className={`due ${ddayClass(c.until)}`}>{kdate(c.until)}까지</span></>}</li>
            ))}
          </ul>
          {wallet.length > 5 && <p className="note"><a href="/wallet">{wallet.length - 5}건 더 보기</a></p>}
        </section>
      )}
      {!view ? (
        <section className="empty">
          <h2>아직 혜택 브리핑이 없어요</h2>
          <p>평일 새벽 매일 실행이 끝나면 만들어져요. 그 전에 프로필을 채워 두면 더 정확하게 찾아요.</p>
          <div className="actions"><a className="btn btn-primary" href="/profile">프로필 입력</a></div>
        </section>
      ) : (
        <>
          {view.open_questions > 0 && (
            <a className="notice notice-link" href="/questions"><strong>답을 기다리는 질문이 {view.open_questions}건 있어요.</strong> 답하면 더 정확하게 판정해요.</a>
          )}
          {(s.urgent || s.fresh || s.changed) ? (
            <p className="brief-summary">
              {s.urgent ? <span>기한 가까움 <strong>{s.urgent}</strong></span> : null}
              {s.fresh ? <span>새로 <strong>{s.fresh}</strong></span> : null}
              {s.changed ? <span>바뀜 <strong>{s.changed}</strong></span> : null}
            </p>
          ) : null}
          {view.groups.map((g: any) => <Group key={g.id} g={g} consts={data.consts} />)}
          {!has(view.groups) ? (
            <section className="empty">
              <h2>지금 확인할 항목이 없어요</h2>
              <p>{view.hidden ? `처리했거나 미룬 항목 ${view.hidden}건은 숨겼어요.` : "이 브리핑에는 보여줄 항목이 없어요."}</p>
            </section>
          ) : view.hidden ? <p className="note">처리했거나 미룬 항목 {view.hidden}건은 숨겼어요.</p> : null}
          {view.left_out ? (
            <p className="note">아직 확정되지 않았거나 신청 기한이 지난 {view.left_out}건은 뺐어요. <a href="/filtered#left-out">걸러낸 것</a>에서 볼 수 있어요.</p>
          ) : null}
        </>
      )}
    </Framed>
  );
}

definePage("benefits", Benefits, { live: liveUnlessMarked });
