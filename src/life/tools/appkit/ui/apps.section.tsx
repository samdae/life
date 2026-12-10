/* 설정 > 보관한 앱, and 설정 > 지운 앱: back to the archive, or gone for good once the app's name is typed. */
import { useState } from "react";
import { kdatetime } from "../../../core/web/ui/fmt";
import { api, refresh } from "../../../core/web/ui/life";
import { BusyButton, ErrorLine, has, messageOf, useBusy } from "../../../core/web/ui/page";
import { defineSection } from "../../../core/web/ui/sections";

function Archived({ data }: { data: any }) {
  if (!has(data.archived_apps)) return null;
  return (
    <section className="card" aria-labelledby="h-archived">
      <h2 id="h-archived">보관한 앱</h2>
      <ul className="list">
        {data.archived_apps.map((a: any) => (
          <li key={a.id} className="list-row" data-key={a.id}><a href={`/apps/${a.id}`}><span className="list-main">{a.icon} {a.name}</span><span className="list-sub">열어서 되살릴 수 있어요</span></a></li>
        ))}
      </ul>
    </section>
  );
}

function DeletedApp({ a }: { a: any }) {
  const [error, setError] = useState("");
  const [typed, setTyped] = useState("");
  const [busy, run] = useBusy();
  const base = `/api/apps/${encodeURIComponent(a.id)}`;
  async function send(key: string, url: string, body?: any) {
    setError("");
    let ok = false;
    await run(key, async () => {
      try {
        await api("POST", url, body);
        ok = true;
      } catch (e) {
        setError(messageOf(e));
      }
    });
    if (ok) refresh();
  }
  function purge(event: any) {
    event.preventDefault();
    const name = typed.trim();
    if (name !== a.name) return;
    send("purge", `${base}/purge`, { name });
  }
  return (
    <li className="list-row" data-key={a.id} data-app-panel="" data-app-id={a.id}><div className="list-body">
      <span className="list-main">{a.icon} {a.name}</span>
      <span className="list-sub">{kdatetime(a.deleted_at)}에 지움 · 기록 {a.count}건{!a.is_owner && " · 만든 사람만 되살리거나 완전히 지울 수 있어요"}</span>
      {a.is_owner && (
        <>
          <div className="actions"><BusyButton className="btn btn-sm" data-app-restore="" busy={busy === "restore"} busyLabel="되살리는 중…" onClick={() => send("restore", `${base}/restore`)}>보관함으로 되살리기</BusyButton></div>
          <details className="fold danger-zone">
            <summary>완전히 지우기</summary>
            <form data-app-purge="" data-app-id={a.id} data-app-name={a.name} onSubmit={purge}>
              <p>이 앱과 기록 {a.count}건을 모두 없애요. 채팅에서도 더는 찾을 수 없고 되돌릴 수 없어요. 앱 이름 ‘{a.name}’을 그대로 적어 주세요.</p>
              <label className="sr-only" htmlFor={`purge-name-${a.id}`}>앱 이름</label>
              <input id={`purge-name-${a.id}`} type="text" autoComplete="off" maxLength={40} data-delete-name="" value={typed} onChange={(e) => setTyped(e.target.value)} />
              <BusyButton type="submit" className="btn btn-danger" disabled={typed.trim() !== a.name} busy={busy === "purge"} busyLabel="지우는 중…">완전히 지우기</BusyButton>
            </form>
          </details>
        </>
      )}
      <ErrorLine text={error} />
    </div></li>
  );
}

function Deleted({ data }: { data: any }) {
  if (!has(data.deleted_apps)) return null;
  return (
    <section className="card" id="deleted" aria-labelledby="h-deleted">
      <h2 id="h-deleted">지운 앱</h2>
      <p className="card-why">지운 앱은 목록에서만 사라지고 기록은 남아 있어요. 채팅에서 물어보면 이 기록까지 찾아 답해요.</p>
      <ul className="rows">{data.deleted_apps.map((a: any) => <DeletedApp key={a.id} a={a} />)}</ul>
    </section>
  );
}

defineSection("settings", "archived", Archived);
defineSection("settings", "deleted", Deleted);
