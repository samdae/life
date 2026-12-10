/* 브라우저 일 (/browse): the box for a new task and the member's earlier ones.
   docs/impl/47-assistant-browse.md. The page is live: the shell redraws it as the worker writes. */
import { useState } from "react";
import { Badge } from "../../../core/web/ui/badge";
import { kdatetime, truncate } from "../../../core/web/ui/fmt";
import { api, confirm, go, refresh, toast } from "../../../core/web/ui/life";
import { BusyButton, definePage, ErrorLine, messageOf, useBusy } from "../../../core/web/ui/page";

export function StatusBadge({ t, kinds }: { t: any; kinds: Record<string, string> }) {
  if (t.status === "queued" || t.status === "running") return <Badge text="하는 중" kind="blue" />;
  if (t.status === "error") return <Badge text="실패" kind="danger" />;
  if (t.status === "stopped") return <Badge text="멈춤" kind="gray" />;
  if (t.result) return <Badge text={kinds[t.result.kind] || "끝남"} kind={t.result.kind === "done" ? "ok" : "warn"} />;
  return null;
}

/* delete a task after asking; on its own page, back to the list */
export async function deleteTask(id: number, after: () => void, fail: (text: string) => void) {
  if (!(await confirm("이 브라우저 일과 기록을 지울까요? 되돌릴 수 없어요.", { ok: "지우기", danger: true }))) return;
  try {
    await api("POST", `/api/browse/${id}/delete`);
    toast("지웠어요.");
    after();
  } catch (e) {
    fail(messageOf(e));
  }
}

function NewTask({ installed }: { installed: boolean }) {
  const [goal, setGoal] = useState("");
  const [url, setUrl] = useState("");
  const [error, setError] = useState("");
  const [busy, run] = useBusy();
  async function submit(event: any) {
    event.preventDefault();
    setError("");
    try {
      const result: any = await run("submit", () => api("POST", "/api/browse", { goal, url }));
      if (!result) return;
      setGoal("");
      setUrl("");
      toast("맡겼어요. 끝나면 알려 드릴게요.");
      go(result.url);
    } catch (e) {
      setError(messageOf(e));
    }
  }
  return (
    <form className="card" data-browse-form="" autoComplete="off" onSubmit={submit}>
      <label className="label" htmlFor="browse-goal">무엇을 해 드릴까요?</label>
      <textarea id="browse-goal" name="goal" rows={3} maxLength={500} required value={goal}
        onChange={(e) => setGoal(e.target.value)} placeholder="예: 집 근처 소아과 중 토요일 오후에 여는 곳 찾기" />
      <label className="label" htmlFor="browse-url">시작할 주소 (모르면 비워 두세요)</label>
      <input id="browse-url" name="url" type="url" inputMode="url" placeholder="https://" value={url}
        onChange={(e) => setUrl(e.target.value)} />
      <BusyButton type="submit" className="btn btn-primary" busy={busy === "submit"} busyLabel="맡기는 중" disabled={!installed}>
        맡기기
      </BusyButton>
      <p className="hint">로그인·결제·주문·신청 제출·보내기는 하지 않고 그 앞에서 멈춰요. 비밀번호·카드·주민번호 칸은 채우지 않아요. 캡차가 나오면 멈춰요.</p>
      {!installed && <p className="error" role="alert">브라우저 도구(Playwright)가 이 PC에 설치되어 있지 않아요.</p>}
      <ErrorLine text={error} />
    </form>
  );
}

function Browse({ data }: { data: any }) {
  const { tasks, installed, kinds } = data;
  const [listError, setListError] = useState("");
  return (
    <>
      <header className="page-head">
        <h1>브라우저 일</h1>
        <p className="sub">인터넷에서 찾아보거나 확인할 일을 맡기면 life가 브라우저를 열어 해 보고 알려 드려요. 몇 분 걸려요.</p>
      </header>
      <NewTask installed={installed} />
      <section className="section" aria-labelledby="browse-past">
        <h2 id="browse-past">맡긴 일</h2>
        {!tasks.length ? (
          <div className="empty"><p>아직 맡긴 일이 없어요. 채팅에서 ‘브라우저로 찾아 줘’라고 해도 돼요.</p></div>
        ) : (
          <>
            <div className="card"><ul className="list">
              {tasks.map((t: any) => {
                const busy = t.status === "queued" || t.status === "running";
                return (
                  <li key={t.id} className="list-row" data-key={`browse-${t.id}`} data-status={t.status}>
                    <a href={`/browse/${t.id}`}>
                      <span className="list-main">{truncate(t.goal, 60)} <StatusBadge t={t} kinds={kinds} /></span>
                      <span className="list-sub">
                        {busy ? `${t.progress || "기다리는 중이에요"} · ` : t.result && t.result.answer ? `${truncate(t.result.answer, 80)} · ` : ""}
                        {kdatetime(t.created_at)}
                      </span>
                    </a>
                    <button type="button" className="btn btn-quiet btn-sm" data-browse-delete={t.id}
                      aria-label={`${truncate(t.goal, 30)} 지우기`}
                      onClick={() => deleteTask(t.id, () => refresh(), setListError)}>지우기</button>
                  </li>
                );
              })}
            </ul></div>
            <ErrorLine text={listError} />
          </>
        )}
      </section>
    </>
  );
}

definePage("browse", Browse);
