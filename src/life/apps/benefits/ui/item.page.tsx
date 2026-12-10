/* One benefit (/items/{id}): what it is, my verdict, my marking, its conditions, steps, changes, quotes,
   sources and versions, and a box for a question about it (which goes to the assistant's 물어보기). */
import { useState } from "react";
import { Badge } from "../../../core/web/ui/badge";
import { kdate, kdatetime, safeUrl } from "../../../core/web/ui/fmt";
import { Framed } from "../../../core/web/ui/frame";
import { api, go, refresh } from "../../../core/web/ui/life";
import { BusyButton, ErrorLine, definePage, has, messageOf, useBusy } from "../../../core/web/ui/page";
import { Chips, Todo, UseButton, VerdictBadge, useMarking } from "./parts";

const unverified = (x: any) => x && x.quote_verified === false;

function Effective({ from, to }: { from: any; to: any }) {
  if (!from && !to) return null;
  return <p className="kv"><span>시행</span> {from ? `${kdate(from)}부터` : ""}{to ? ` ${kdate(to)}까지` : ""}</p>;
}

function KindHide({ use, data }: { use: any; data: any }) {
  const [error, setError] = useState("");
  const [busy, run] = useBusy();
  const hidden = data.hidden_kinds.includes(use.kind);
  async function press() {
    setError("");
    let ok = false;
    await run("kind", async () => {
      try {
        await api("POST", `/api/kinds/${encodeURIComponent(use.kind)}`, { hidden: !hidden });
        ok = true;
      } catch (e) {
        setError(messageOf(e));
      }
    });
    if (ok) refresh();
  }
  return (
    <div className="actions" data-state-panel="">
      <BusyButton className="btn btn-quiet" data-kind-hide={use.kind} data-hidden={hidden ? "0" : "1"} busy={busy === "kind"} onClick={press}>
        {hidden ? `${data.kind_labels[use.kind]} 종류 다시 보기` : `이런 종류(${data.kind_labels[use.kind]})는 참고로만`}
      </BusyButton>
      <ErrorLine text={error} />
    </div>
  );
}

function StateCard({ data }: { data: any }) {
  const { item, state, use, act, others } = data;
  const p = use ? use.pattern : null;
  const marking = useMarking(item.id, false);
  const [until, setUntil] = useState<string>(state && state.until_day ? state.until_day : "");
  const b = (key: string) => marking.busy === key;
  let text;
  if (!state) text = "아직 처리하지 않았어요.";
  else if (state.state === "using") text = `${p === "ongoing" ? "받는 중" : "쓰는 중"}으로 표시했어요. 앱 서랍의 '내 혜택'에 있어요.`;
  else if (state.state === "done" && state.until_day) text = `했다고 표시했어요. ${kdate(state.until_day)}에 다시 보여드려요.`;
  else if (state.state === "done") text = act.state === "done" && act.note ? act.note : "끝났다고 표시했어요.";
  else if (state.state === "ignored") text = "관심 없음으로 표시했어요.";
  else text = `${kdate(state.snooze_until)}까지 나중으로 미뤘어요.`;
  return (
    <section className="card" aria-labelledby="h-state" data-state-panel="" data-item-id={item.id}>
      <h2 id="h-state">내 처리 상태</h2>
      <p className="card-why" data-state-text="">{text}</p>
      {has(others) && <p className="note">가족: {others.map((o: any) => o.label).join(", ")}. 가구 단위 혜택이면 한 사람만 신청하면 돼요.</p>}
      {state && state.state === "using" ? (
        <>
          <div className="field">
            <label className="label" htmlFor="until-day">언제까지 쓰나요</label>
            <input id="until-day" type="date" value={until} onChange={(e) => setUntil(e.target.value)} />
          </div>
          <div className="actions">
            <BusyButton className="btn btn-primary" data-set-state="using" busy={b("until")} onClick={() => marking.mark({ state: "using", until }, "until")}>기간 저장</BusyButton>
            <BusyButton className="btn" data-set-state="done" busy={b("done")} onClick={() => marking.mark({ state: "done" }, "done")}>끝났어요</BusyButton>
            <BusyButton className="btn btn-quiet" data-set-state="clear" busy={b("clear")} onClick={() => marking.mark({ state: null }, "clear")}>표시 지우기</BusyButton>
          </div>
        </>
      ) : (
        <div className="actions">
          <UseButton a={act} consts={data.consts} marking={marking} />
          {p !== "repeat" && p !== "ongoing" && !(use && (use.kind === "duty" || use.kind === "other")) && (
            <BusyButton className="btn" data-set-state="using" busy={b("using")} onClick={() => marking.mark({ state: "using" }, "using")}>계속 쓰는 혜택이에요</BusyButton>
          )}
          <BusyButton className="btn" data-set-state="ignored" busy={b("ignored")} onClick={() => marking.mark({ state: "ignored" }, "ignored")}>관심 없음</BusyButton>
          <BusyButton className="btn" data-set-state="later" busy={b("later")} onClick={() => marking.mark({ state: "later" }, "later")}>나중에</BusyButton>
          {state && <BusyButton className="btn btn-quiet" data-set-state="clear" busy={b("clear")} onClick={() => marking.mark({ state: null }, "clear")}>표시 지우기</BusyButton>}
        </div>
      )}
      <ErrorLine text={marking.error} />
    </section>
  );
}

/* 이 항목에 대해 물어보기: the question waits for the assistant, whose page (물어보기) shows it. */
function AskBox({ itemId }: { itemId: any }) {
  const [text, setText] = useState("");
  const [error, setError] = useState("");
  const [busy, run] = useBusy();
  async function send(event: any) {
    event.preventDefault();
    const question = text.trim();
    setError("");
    if (!question) {
      setError("질문을 입력해 주세요.");
      return;
    }
    let sent = false;
    await run("ask", async () => {
      try {
        await api("POST", "/api/ask", { question, item_id: Number(itemId) });
        sent = true;
      } catch (e) {
        setError(messageOf(e));
      }
    });
    if (sent) go("/ask");
  }
  return (
    <section className="card" aria-labelledby="h-ask">
      <h2 id="h-ask">이 항목에 대해 물어보기</h2>
      <form data-ask-form="" data-item-id={itemId} onSubmit={send}>
        <label className="label" htmlFor="ask-q">궁금한 점</label>
        <textarea id="ask-q" name="question" rows={3} maxLength={2000} required placeholder="예: 제 경우에도 받을 수 있나요?" value={text} onChange={(e) => setText(e.target.value)} />
        <ErrorLine text={error} />
        <BusyButton type="submit" className="btn btn-primary" busy={busy === "ask"}>물어보기</BusyButton>
      </form>
    </section>
  );
}

function Item({ data }: { data: any }) {
  const { item, body, match, use, evidence, sources, versions, amendments } = data;
  const consts = data.consts;
  const benefit = body.benefit;
  const notFound = (evidence || []).filter((ev: any) => !ev.verified).length;
  return (
    <Framed frame={data.frame} plain={(b) => b}>
      <header className="page-head">
        <p className="eyebrow">{consts.domain_labels[item.domain] || item.domain}</p>
        <h1>{item.title}</h1>
        <div className="meta">
          <Badge text={item.status} kind="gray" />
          {!item.confirmed && <Badge text="미확정" kind="blue" />}
          {item.basis_note && <Badge text="전년도 자료" kind="purple" />}
          {item.tax_year && <span className="meta-text">{item.tax_year}년 귀속</span>}
        </div>
      </header>
      {item.status === "종료" && <p className="notice">끝난 항목이에요.{item.ended_at ? ` ${kdate(item.ended_at)}에 끝났어요.` : ""}{item.ended_reason ? ` ${item.ended_reason}` : ""}</p>}
      {item.basis_note && <p className="notice">{item.basis_note}</p>}

      <section className="card" aria-labelledby="h-summary">
        <h2 id="h-summary">요약</h2>
        <p className="prewrap">{item.summary}</p>
        {body.audience && <p className="kv"><span>대상</span> {body.audience}</p>}
        <Effective from={item.effective_from} to={item.effective_to} />
        <p className="kv"><span>마지막 확인</span> {kdatetime(item.last_verified_at)}</p>
      </section>

      {match && (
        <section className="card" aria-labelledby="h-match">
          <h2 id="h-match">내 판정</h2>
          <div className="meta"><VerdictBadge verdict={match.verdict} />
            {match.unverified && <Badge text="원문 확인 필요" kind="danger" />}
            {data.match_stale && <Badge text="재판정 대기" kind="gray" />}</div>
          {match.headline && <p className="card-title">{match.headline}</p>}
          <p className="card-why prewrap">{match.why}</p>
          {has(match.todo) && <Todo rows={match.todo} />}
          {has(match.missing) && (
            <>
              <p className="kv"><span>더 알려주면 좋은 것</span></p>
              <ul className="plain">{match.missing.map((m: any, i: number) => <li key={i}>{m.question}</li>)}</ul>
            </>
          )}
          {use && (
            <>
              <p className="kv"><span>등급</span> {data.grade ? `${data.grade}등급` : "-"}
                {" "}<Chips list={data.grade_chips} />
                {" "}<span className="meta-text">{data.kind_labels[use.kind] || ""}</span></p>
              <p className="kv"><span>쓰는 방식</span> {consts.use_labels[use.pattern] || ""}
                {use.until_text && <> <span className="meta-text">({use.until_text})</span></>}</p>
              {use.how && <p className="card-use"><strong>쓸 때</strong> {use.how}</p>}
              {data.hideable_kinds.includes(use.kind) && <KindHide use={use} data={data} />}
            </>
          )}
        </section>
      )}

      <StateCard data={data} />

      {has(body.conditions) && (
        <section className="card" aria-labelledby="h-cond">
          <h2 id="h-cond">조건</h2>
          <ul className="plain">
            {body.conditions.map((c: any, i: number) => (
              <li key={i}>{c.text}
                {c.hard && <> <Badge text="필수 요건" kind="gray" /></>}
                {unverified(c) && <> <Badge text="원문 확인 필요" kind="danger" /></>}</li>
            ))}
          </ul>
        </section>
      )}

      {benefit && (benefit.text || benefit.rate_text || benefit.limit_text) && (
        <section className="card" aria-labelledby="h-benefit">
          <h2 id="h-benefit">혜택</h2>
          {benefit.text && <p className="prewrap">{benefit.text}</p>}
          {benefit.rate_text && <p className="kv"><span>비율</span> {benefit.rate_text}</p>}
          {benefit.limit_text && <p className="kv"><span>한도</span> {benefit.limit_text}</p>}
          {unverified(benefit) && <Badge text="원문 확인 필요" kind="danger" />}
        </section>
      )}

      {has(body.actions) && (
        <section className="card" aria-labelledby="h-actions">
          <h2 id="h-actions">할 일과 준비물</h2>
          <Todo rows={body.actions} dueText />
        </section>
      )}

      {has(body.changes) && (
        <section className="card" aria-labelledby="h-changes">
          <h2 id="h-changes">달라지는 점</h2>
          <ul className="plain">
            {body.changes.map((c: any, i: number) => (
              <li key={i}>{c.text}{c.effective_from && <> <span className="meta-text">({kdate(c.effective_from)}부터)</span></>}
                {unverified(c) && <> <Badge text="원문 확인 필요" kind="danger" /></>}</li>
            ))}
          </ul>
        </section>
      )}

      {has(amendments) && (
        <section className="card" aria-labelledby="h-amend">
          <h2 id="h-amend">함께 볼 변경·보충</h2>
          <ul className="timeline">
            {amendments.map((a: any, i: number) => (
              <li key={i}>
                <p className="timeline-head"><strong>{a.as_of ? kdate(a.as_of) : "날짜 미상"}</strong>
                  {a.confirmed === false && <> <Badge text="미확정" kind="blue" /></>}</p>
                {a.doc_title && <p className="meta-text">{a.doc_url ? <a href={safeUrl(a.doc_url)} target="_blank" rel="noopener noreferrer">{a.doc_title}</a> : a.doc_title}</p>}
                {a.change_summary && <p className="prewrap">{a.change_summary}</p>}
                <Effective from={a.effective_from} to={a.effective_to} />
                {has(a.changes) && (
                  <ul className="plain">
                    {a.changes.map((c: any, j: number) => (
                      <li key={j}>{c.text}{c.effective_from && <> <span className="meta-text">({kdate(c.effective_from)}부터)</span></>}
                        {unverified(c) && <> <Badge text="원문 확인 필요" kind="danger" /></>}</li>
                    ))}
                  </ul>
                )}
                {has(a.actions) && <Todo rows={a.actions} dueText />}
              </li>
            ))}
          </ul>
        </section>
      )}

      {has(evidence) && (
        <section className="card" aria-labelledby="h-evidence">
          <h2 id="h-evidence">근거 인용</h2>
          {notFound > 0 && <p className="card-why">원문에서 찾지 못한 구절이 {notFound}개 있어요. 원문을 직접 확인해 주세요.</p>}
          <details className="fold" open={notFound > 0 || evidence.length <= 4 ? true : undefined}>
            <summary>원문에서 옮긴 구절 {evidence.length}개</summary>
            <ul className="evidence">
              {evidence.map((ev: any, i: number) => (
                <li key={i}>
                  <p className="evidence-claim">{ev.claim}
                    {" "}{ev.verified ? <Badge text="원문에서 확인함" kind="ok" /> : <Badge text="원문에서 못 찾음" kind="danger" />}</p>
                  <blockquote className="prewrap">{ev.quote}</blockquote>
                  {ev.doc_title && <p className="meta-text">{ev.doc_title}</p>}
                </li>
              ))}
            </ul>
          </details>
        </section>
      )}

      {has(sources) && (
        <section className="card" aria-labelledby="h-sources">
          <h2 id="h-sources">원문</h2>
          <ul className="plain">
            {sources.map((s: any, i: number) => (
              <li key={i}><a href={safeUrl(s.doc_url)} target="_blank" rel="noopener noreferrer">{s.doc_title}</a>
                {" "}<span className="meta-text">{s.doc_publisher || ""}{s.doc_published_at ? ` · ${kdate(s.doc_published_at)}` : ""}{s.section_heading ? ` · ${s.section_heading}` : ""}</span>
                {s.stale && <> <Badge text="오래된 자료" kind="gray" /></>}</li>
            ))}
          </ul>
        </section>
      )}

      {has(versions) && (
        <section className="card" aria-labelledby="h-versions">
          <h2 id="h-versions">변경 이력</h2>
          <ul className="timeline">
            {versions.map((v: any, i: number) => (
              <li key={v.version}><p className="timeline-head"><strong>버전 {v.version}</strong> <span className="meta-text">{kdatetime(v.created_at)}</span></p>
                <p className="prewrap">{v.change_summary || (i === versions.length - 1 ? "처음 등록" : "내용 확인")}</p></li>
            ))}
          </ul>
        </section>
      )}

      <AskBox itemId={item.id} />
    </Framed>
  );
}

definePage("item", Item);
