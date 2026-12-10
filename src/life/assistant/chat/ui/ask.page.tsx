/* 물어보기 (/ask): send a question about the collected policy documents, wait while its answer is
   made, see past questions with their quotes. docs/impl/41-assistant-chat.md
   An app may show the page under its own tabs (registry.frame: 정부 혜택); else it stands in a sheet.
   The page polls its own answers (live: false). */
import { useRef, useState } from "react";
import { Badge } from "../../../core/web/ui/badge";
import { emph, kdatetime, safeUrl } from "../../../core/web/ui/fmt";
import { Framed } from "../../../core/web/ui/frame";
import { api, go } from "../../../core/web/ui/life";
import { BusyButton, definePage, ErrorLine, has, messageOf, useBusy } from "../../../core/web/ui/page";
import { useWaiting } from "../../../core/web/ui/wait";

const waitingNow = (a: any) => a.status === "queued" || a.status === "running";

function Answer({ a, follow }: { a: any; follow: (text: string) => void }) {
  if (waitingNow(a)) {
    return <p className="card-why waiting" role="status">{a.status === "queued" ? "차례를 기다리는 중이에요." : "문서를 읽고 답을 만드는 중이에요. 1~2분 걸릴 수 있어요."}</p>;
  }
  if (a.status === "error") return <p className="error-box" role="alert">{a.error || "답을 만들지 못했어요."}</p>;
  const ans = a.answer;
  if (!ans) return <p className="card-why">답이 비어 있어요.</p>;
  return (
    <>
      {ans.uncertain && <div className="meta"><Badge text="확실하지 않아요" kind="warn" /></div>}
      <p className="answer prewrap">{emph(ans.answer)}</p>
      {has(ans.citations) && (
        <>
          <h4 className="small-head">인용</h4>
          <ul className="evidence">
            {ans.citations.map((c: any, i: number) => (
              <li key={i}>
                <blockquote className="prewrap">{c.quote}</blockquote>
                <p className="meta-text">
                  {c.verified ? <Badge text="원문에서 확인함" kind="ok" /> : <Badge text="원문에서 못 찾음" kind="danger" />}{" "}
                  {c.doc_title && (c.doc_url ? <a href={safeUrl(c.doc_url)} target="_blank" rel="noopener noreferrer">{c.doc_title}</a> : c.doc_title)}
                </p>
              </li>
            ))}
          </ul>
        </>
      )}
      {has(ans.missing) && (
        <>
          <h4 className="small-head">더 알려주면 정확해져요</h4>
          <ul className="plain">{ans.missing.map((m: any, i: number) => <li key={i}>{m.question}</li>)}</ul>
        </>
      )}
      {has(ans.followups) && (
        <>
          <h4 className="small-head">이어서 물어보기</h4>
          <div className="chips">
            {ans.followups.map((f: string, i: number) => <button key={i} type="button" className="chip" data-followup={f} onClick={() => follow(f)}>{f}</button>)}
          </div>
        </>
      )}
    </>
  );
}

function Ask({ data }: { data: any }) {
  const [text, setText] = useState("");
  const [error, setError] = useState("");
  const [busy, run] = useBusy();
  const box = useRef<HTMLTextAreaElement>(null);
  const asks: any[] = data.asks;
  const focus = data.focus;
  const redraw = useWaiting(asks.filter(waitingNow).map((a) => ({ key: String(a.id), url: `/api/ask/${encodeURIComponent(a.id)}` })));

  async function submit(event: any) {
    event.preventDefault();
    setError("");
    const question = text.trim();
    if (!question) {
      setError("질문을 입력해 주세요.");
      return;
    }
    const body: any = { question };
    if (focus) body.item_id = Number(focus.id);
    try {
      const sent = await run("send", () => api("POST", "/api/ask", body));
      if (sent === undefined) return;
    } catch (e) {
      setError(messageOf(e));
      return;
    }
    if (location.pathname === "/ask") {
      setText(""); /* the box stays on the page when it is drawn again in place */
      redraw();
    } else {
      go("/ask");
    }
  }

  function follow(question: string) {
    setText(question);
    const el = box.current;
    if (!el) return;
    el.focus();
    el.scrollIntoView({ block: "center" });
  }

  const subjects = data.subjects || {};
  return (
    <Framed frame={data.frame} plain={(body) => <div className="sheet">{body}</div>}>
      <header className="page-head">
        <h1>물어보기</h1>
        <p className="sub">모은 정책 문서를 바탕으로 답하고, 원문 인용을 붙여요.</p>
      </header>
      <form className="card" data-ask-form="" data-item-id={focus ? focus.id : undefined} onSubmit={submit}>
        {focus && <p className="card-why"><a href={focus.url}>{focus.title}</a>에 대해 묻는 중이에요.</p>}
        <label className="label" htmlFor="ask-q">궁금한 점</label>
        <textarea ref={box} id="ask-q" name="question" rows={4} maxLength={2000} required placeholder="예: 월세 세액공제를 받으려면 무엇이 필요한가요?"
          value={text} onChange={(e) => setText(e.target.value)} />
        <ErrorLine text={error} />
        <BusyButton type="submit" className="btn btn-primary" busy={busy === "send"} busyLabel="보내는 중…">물어보기</BusyButton>
      </form>
      <section className="section" aria-labelledby="past">
        <h2 id="past">지난 질문</h2>
        {!asks.length && <div className="empty"><p>아직 물어본 내용이 없어요.</p></div>}
        {asks.map((a) => {
          const subject = a.item_id ? subjects[a.item_id] : null;
          return (
            <article key={a.id} className="card" id={`ask-${a.id}`} data-key={`ask-${a.id}`} data-ask="" data-ask-id={a.id} data-status={a.status}>
              <p className="meta-text">{kdatetime(a.created_at)}{subject && <> · <a href={subject.url}>{subject.title}</a></>}</p>
              <h3 className="card-title prewrap">{a.question}</h3>
              <Answer a={a} follow={follow} />
            </article>
          );
        })}
      </section>
    </Framed>
  );
}

/* 인용 보기 in the chat opens the page at one question */
function start(root: HTMLElement): boolean {
  const aimed = /^#ask-\d+$/.test(location.hash) ? root.querySelector(location.hash) : null;
  if (aimed) {
    aimed.scrollIntoView({ block: "start" });
    return true;
  }
  return false;
}

definePage("ask", Ask, { live: false, start });
