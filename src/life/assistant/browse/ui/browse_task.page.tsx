/* One 브라우저 일 (/browse/<id>): where it is, what it found, the steps it took.
   docs/impl/47-assistant-browse.md. Live: the shell redraws it as the worker writes. */
import { useState, type ReactNode } from "react";
import { Badge } from "../../../core/web/ui/badge";
import { kdatetime, truncate } from "../../../core/web/ui/fmt";
import { api, go, refresh } from "../../../core/web/ui/life";
import { BusyButton, definePage, ErrorLine, messageOf, useBusy } from "../../../core/web/ui/page";
import { deleteTask } from "./browse.page";

function stepText(s: any): ReactNode {
  switch (s.action) {
    case "open": return `열기 ${truncate(s.url, 60)}`;
    case "click": return `누르기${s.target ? ` ‘${truncate(s.target, 40)}’` : ""}`;
    case "fill": return `쓰기${s.target ? ` ‘${truncate(s.target, 30)}’` : ""}: ${truncate(s.text, 40)}`;
    case "select": return `고르기 ${truncate(s.text, 40)}`;
    case "press": return `${s.text} 키`;
    case "scroll_down": return "아래로";
    case "scroll_up": return "위로";
    case "back": return "뒤로";
    case "done": return "끝";
    case "stop": return "멈춤";
    default: return s.action;
  }
}

function Running({ t, maxSteps }: { t: any; maxSteps: number }) {
  const [error, setError] = useState("");
  const [busy, run] = useBusy();
  async function stop() {
    try {
      await run("stop", () => api("POST", `/api/browse/${t.id}/stop`));
      refresh();
    } catch (e) {
      setError(messageOf(e));
    }
  }
  return (
    <section className="card" data-key="browse-state">
      <p className="card-why waiting" role="status">{t.progress || "기다리는 중이에요"}</p>
      <p className="hint">이 화면을 닫아도 계속해요. 끝나면 알림으로 알려 드려요. 많아야 {maxSteps}단계까지 해요.</p>
      <BusyButton className="btn" data-browse-stop={t.id} busy={busy === "stop"} busyLabel="멈추는 중" onClick={stop}>멈추기</BusyButton>
      <ErrorLine text={error} />
    </section>
  );
}

function BrowseTask({ data }: { data: any }) {
  const { t, kinds, max_steps: maxSteps } = data;
  const [listError, setListError] = useState("");
  const busy = t.status === "queued" || t.status === "running";
  const r = t.result;
  let state: ReactNode = null;
  if (busy) state = <Running t={t} maxSteps={maxSteps} />;
  else if (t.status === "error") state = <p className="error-box" role="alert">{t.error || "브라우저 일을 하지 못했어요."}</p>;
  else if (t.status === "stopped") state = <p className="notice">멈췄어요.</p>;
  else if (r) state = (
    <section className="card" data-key="browse-result" aria-labelledby="browse-answer">
      <div className="meta"><Badge text={kinds[r.kind] || "끝남"} kind={r.kind === "done" ? "ok" : "warn"} /></div>
      <h2 id="browse-answer" className="card-title">결과</h2>
      <p className="answer prewrap">{r.answer || "알려 드릴 내용이 없어요."}</p>
      {r.url && !r.url.startsWith("about:") && (
        <p className="hint">마지막 페이지: <a href={r.url} target="_blank" rel="noopener noreferrer">{r.title || truncate(r.url, 60)}</a></p>
      )}
      {r.kind === "handoff" && <p className="hint">링크를 열어 거기서부터 직접 해 주세요.</p>}
    </section>
  );
  return (
    <>
      <header className="page-head">
        <p className="sub"><a href="/browse">브라우저 일</a></p>
        <h1>{truncate(t.goal, 80)}</h1>
        <p className="sub">{kdatetime(t.created_at)}에 맡김{t.start_url ? ` · ${truncate(t.start_url, 60)}에서 시작` : ""}</p>
      </header>
      <div data-browse-task={t.id} data-status={t.status}>{state}</div>
      {t.steps && t.steps.length > 0 && (
        <section className="section" aria-labelledby="browse-steps">
          <h2 id="browse-steps">한 일 <span className="count">{t.steps.length}</span></h2>
          <div className="card"><ol className="plain">
            {t.steps.map((s: any, i: number) => (
              <li key={i} data-key={`step-${i + 1}`}>
                <span className="list-main">{stepText(s)}</span>
                {s.thought && <><br /><span className="meta-text">{s.thought}</span></>}
                {s.error && <><br /><span className="meta-text">실패: {s.error}</span></>}
              </li>
            ))}
          </ol></div>
        </section>
      )}
      {!busy && (
        <>
          <p><button type="button" className="btn btn-quiet" data-browse-delete={t.id}
            onClick={() => deleteTask(t.id, () => go("/browse"), setListError)}>이 기록 지우기</button></p>
          <ErrorLine text={listError} />
        </>
      )}
    </>
  );
}

definePage("browse_task", BrowseTask);
