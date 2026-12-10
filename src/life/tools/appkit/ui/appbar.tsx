/* The bar on top of an app (its own screen or the basic screen): back home, its name, and its menu
   (앱 화면 / 기본 화면, the links other domains add, 자동 작업 · 계정, 채팅으로 고치기, 되돌리기, 날짜 알림,
   같이 쓰기, 마무리하기, 보관하기, 완전히 지우기). Also what both pages do to the app: a call that is
   done, then the page again (usePanels), and the two sheets. The server's data: routes.app_bar. */
import { useEffect, useRef, useState } from "react";
import { api, confirm, go, refresh, toast } from "../../../core/web/ui/life";
import { BusyButton, ErrorLine, messageOf, useBusy } from "../../../core/web/ui/page";
import { openSheet, type Sheet } from "../../../core/web/ui/sheet";

export const appApi = (id: number | string) => `/api/apps/${encodeURIComponent(id)}`;

/* A call of a panel (the menu, a notice, a list of records): asked first when `ask` is given, busy
   while it runs, a refusal shown in that panel's error line; then the page is drawn again. */
export function usePanels() {
  const [busy, run] = useBusy();
  const [errors, setErrors] = useState<Record<string, string>>({});
  async function call(panel: string, key: string, url: string, body?: any, ask?: [string, any?]): Promise<boolean> {
    if (ask && !(await confirm(ask[0], ask[1]))) return false;
    setErrors((e) => ({ ...e, [panel]: "" }));
    let ok = false;
    await run(key, async () => {
      try {
        await api("POST", url, body);
        ok = true;
      } catch (e) {
        setErrors((old) => ({ ...old, [panel]: messageOf(e) }));
      }
    });
    if (ok) refresh();
    return ok;
  }
  return { busy, errors, call };
}

function ago(iso: string): string {
  if (!iso) return "";
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return "방금";
  if (s < 3600) return `${Math.floor(s / 60)}분 전`;
  if (s < 86400) return `${Math.floor(s / 3600)}시간 전`;
  return `${Math.floor(s / 86400)}일 전`;
}

const ACCOUNT_LABELS: Record<string, string> = { id: "아이디", password: "비밀번호", email: "이메일", token: "토큰", phone: "전화번호" };

/* An account's values: saved to life's server only. `after`: once the sheet has closed. */
function openAccountForm(appId: number, account: any, after: () => void) {
  function Body({ sheet }: { sheet: Sheet }) {
    const [values, setValues] = useState<Record<string, string>>({});
    const [error, setError] = useState("");
    const [busy, run] = useBusy();
    async function save() {
      setError("");
      let ok = false;
      await run("save", async () => {
        try {
          await api("POST", `${appApi(appId)}/accounts/${encodeURIComponent(account.key)}`, { values });
          ok = true;
        } catch (e) {
          setError(messageOf(e));
        }
      });
      if (!ok) return;
      sheet.close(true);
      toast("계정을 저장했어요.");
      sheet.closed.then(after);
    }
    return (
      <div className="stack">
        {account.fields.map((f: string) => (
          <div key={f}>
            <label className="label" htmlFor={`acc-${account.key}-${f}`}>{ACCOUNT_LABELS[f] || f}</label>
            <input id={`acc-${account.key}-${f}`} type={f === "password" ? "password" : "text"}
              autoComplete={f === "password" ? "current-password" : "username"} value={values[f] || ""}
              onChange={(e) => setValues({ ...values, [f]: e.target.value })} />
          </div>
        ))}
        <p className="hint">이 값은 life 서버에만 저장되고, 화면·채팅·AI에는 보이지 않아요.</p>
        <ErrorLine text={error} />
        <sheet.Foot>
          <button type="button" className="btn" onClick={() => sheet.close()}>취소</button>
          <BusyButton className="btn btn-primary" busy={busy === "save"} onClick={save}>저장</BusyButton>
        </sheet.Foot>
      </div>
    );
  }
  openSheet(account.label, (sheet) => <Body sheet={sheet} />);
}

function JobRow({ appId, name, job }: { appId: number; name: string; job: any }) {
  const [busy, run] = useBusy();
  const last = job.last;
  let meta = job.every_label + (job.when ? ` · ${job.when}` : "");
  meta += last && last.finished_at ? ` · ${ago(last.finished_at)}${last.ok ? " 성공" : " 실패"}` : last ? " · 도는 중" : " · 아직 안 돌았어요";
  async function runNow() {
    try {
      await run("run", async () => {
        const r = await api("POST", `${appApi(appId)}/jobs/${encodeURIComponent(job.key)}/run`);
        toast(r.ok ? "실행했어요." : `실패했어요: ${r.error || ""}`);
      });
    } catch (e) {
      toast(messageOf(e, "실행하지 못했어요.")); /* refused: running already, not in use */
    }
  }
  const failed = job.stopped || (last && last.ok === false);
  return (
    <li className="code-row">
      <div className="code-row-text">
        <strong>{job.label}</strong>
        <span className="meta-text">{meta}</span>
        {job.stopped ? <span className="error-text">세 번 이어서 실패해 멈췄어요: {(last && last.error) || ""}</span>
          : last && last.ok === false ? <span className="error-text">{last.error || ""}</span> : null}
      </div>
      <BusyButton className="btn btn-sm" busy={busy === "run"} busyLabel="실행하는 중…" onClick={runNow}>지금 실행</BusyButton>
      {failed && (
        <a className="btn btn-sm btn-quiet" href={`/chat?say=${encodeURIComponent(`${name} 앱 자동 작업 '${job.label}' 고쳐줘. 오류: ${(last && last.error) || ""}`)}`}>고치기</a>
      )}
    </li>
  );
}

/* 자동 작업 · 계정: the app's jobs (last run, run now) and the member's accounts. An account saved or
   deleted closes the sheet, then the page is drawn again; a page opened for its accounts
   (/apps/<id>#accounts) gets the sheet back instead, with what is saved now. */
export async function openCodeSheet(appId: number, name: string) {
  const jobs = (await api("GET", `${appApi(appId)}/jobs`)).jobs;
  const accounts = (await api("GET", `${appApi(appId)}/accounts`)).accounts;

  function changed(sheet: Sheet) {
    sheet.close(true);
    sheet.closed.then(() => {
      if (location.hash === "#accounts") openCodeSheet(appId, name).catch(() => {});
      else refresh();
    });
  }

  async function removeAccount(sheet: Sheet, account: any) {
    if (!(await confirm("저장한 계정 값을 지울까요?", { ok: "지우기", danger: true }))) return;
    try {
      await api("POST", `${appApi(appId)}/accounts/${encodeURIComponent(account.key)}/delete`);
    } catch (e) {
      toast(messageOf(e, "지우지 못했어요."));
      return;
    }
    changed(sheet);
  }

  openSheet("자동 작업 · 계정", (sheet) => (
    <div className="stack code-sheet">
      {jobs.length > 0 && (
        <>
          <h3 className="label">자동 작업</h3>
          <ul className="list-plain">{jobs.map((job: any) => <JobRow key={job.key} appId={appId} name={name} job={job} />)}</ul>
        </>
      )}
      {accounts.length > 0 && (
        <>
          <h3 className="label">계정</h3>
          <ul className="list-plain">
            {accounts.map((account: any) => (
              <li key={account.key} className="code-row">
                <div className="code-row-text"><strong>{account.label}</strong><span className="meta-text">{account.filled ? "넣었어요" : "아직 없어요"}</span></div>
                <button type="button" className={`btn btn-sm${account.filled ? "" : " btn-primary"}`}
                  onClick={() => openAccountForm(appId, account, () => changed(sheet))}>{account.filled ? "바꾸기" : "넣기"}</button>
                {account.filled && <button type="button" className="btn btn-sm btn-quiet" onClick={() => removeAccount(sheet, account)}>지우기</button>}
              </li>
            ))}
          </ul>
        </>
      )}
      {!jobs.length && !accounts.length && <p>이 앱은 화면에서 부르는 기능만 있어요.</p>}
    </div>
  ));
}

/* 완전히 지우기 (the one who made the app): its name is typed, then the app, its records, its code and
   the saved accounts go for good. */
function openPurgeSheet(app: any, text: string) {
  function Body({ sheet }: { sheet: Sheet }) {
    const [typed, setTyped] = useState("");
    const [error, setError] = useState("");
    const [busy, run] = useBusy();
    const named = typed.trim() === app.name;
    async function purge(e?: React.FormEvent) {
      if (e) e.preventDefault();
      if (!named) return;
      setError("");
      let ok = false;
      await run("purge", async () => {
        try {
          await api("POST", `${appApi(app.id)}/purge`, { name: typed.trim() });
          ok = true;
        } catch (err) {
          setError(messageOf(err));
        }
      });
      if (!ok) return;
      sheet.close(true);
      await sheet.closed;
      toast(`‘${app.name}’ 앱을 완전히 지웠어요.`);
      go("/apps");
    }
    return (
      <form data-purge-form="" noValidate onSubmit={purge}>
        <p>{text}</p>
        <p>앱 이름 &lsquo;{app.name}&rsquo;을 그대로 적어 주세요.</p>
        <label className="sr-only" htmlFor={`purge-name-${app.id}`}>앱 이름</label>
        <input id={`purge-name-${app.id}`} type="text" autoComplete="off" maxLength={40} data-delete-name=""
          value={typed} onChange={(e) => setTyped(e.target.value)} />
        <ErrorLine text={error} />
        <sheet.Foot>
          <button type="button" className="btn" onClick={() => sheet.close()}>취소</button>
          <BusyButton className="btn btn-danger" busy={busy === "purge"} busyLabel="지우는 중…" disabled={!named} onClick={() => purge()}>완전히 지우기</BusyButton>
        </sheet.Foot>
      </form>
    );
  }
  openSheet("완전히 지우기", (sheet) => <Body sheet={sheet} />, { focus: "[data-delete-name]" });
}

export function AppBar({ bar, panels }: { bar: any; panels: ReturnType<typeof usePanels> }) {
  const app = bar.app;
  const menu = useRef<HTMLDetailsElement>(null);
  const base = appApi(app.id);
  const active = app.status === "active";
  const { busy, errors } = panels;

  /* a new app with accounts to fill: the sheet opens by itself (/apps/<id>#accounts) */
  useEffect(() => {
    if (location.hash === "#accounts" && active && bar.has_code) openCodeSheet(app.id, app.name).catch(() => {});
  }, [app.id]); // eslint-disable-line react-hooks/exhaustive-deps

  async function call(key: string, url: string, body?: any, ask?: [string, any?]) {
    if (await panels.call("menu", key, url, body, ask) && menu.current) menu.current.open = false; /* done: the menu closes */
  }
  function sheet(open: () => void) {
    if (menu.current) menu.current.open = false; /* the menu closes under the sheet */
    open();
  }
  const share = !app.shared;
  return (
    <header className={`appbar accent-${bar.color}`}>
      <a className="appbar-back" href="/apps" aria-label="홈으로">
        <svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M15 5l-7 7 7 7" /></svg>
      </a>
      <h1 className="appbar-title"><span className="appbar-icon" aria-hidden="true">{bar.icon}</span>{app.name}</h1>
      <details ref={menu} className="appbar-menu" data-app-panel="" data-app-id={app.id}>
        <summary aria-label="앱 메뉴">
          <svg viewBox="0 0 24 24" width="24" height="24" fill="currentColor" aria-hidden="true"><circle cx="5" cy="12" r="2" /><circle cx="12" cy="12" r="2" /><circle cx="19" cy="12" r="2" /></svg>
        </summary>
        <div className="menu-sheet">
          {bar.has_screen && active && (bar.basic
            ? <a className="menu-item" href={`/apps/${app.id}`}>앱 화면으로</a>
            : <a className="menu-item" href={`/apps/${app.id}?view=basic`}>기본 화면 (기록 목록)</a>)}
          {bar.menu_links.map((l: any, i: number) => (
            <a key={i} className="menu-item" href={l.url}>{l.label}{l.count ? ` ${l.count}건` : ""}</a>
          ))}
          {active && (
            <>
              {bar.has_code && (
                <button type="button" className="menu-item" data-app-code="" data-app-name={app.name}
                  onClick={() => sheet(() => openCodeSheet(app.id, app.name).catch((e) => toast(messageOf(e, "불러오지 못했어요."))))}>자동 작업 · 계정</button>
              )}
              <a className="menu-item" href={`/chat?say=${encodeURIComponent(bar.fix_say)}`}>채팅으로 고치기</a>
              {app.has_prev && (
                <BusyButton className="menu-item" data-app-undo="" busy={busy === "undo"}
                  onClick={() => call("undo", `${base}/undo`, undefined, ["바로 전 설계로 되돌릴까요?"])}>바로 전으로 되돌리기</BusyButton>
              )}
              <BusyButton className="menu-item" data-app-remind={app.remind ? "false" : "true"} busy={busy === "remind"}
                onClick={() => call("remind", `${base}/remind`, { on: !app.remind })}>{app.remind ? "날짜 알림 끄기" : "날짜 알림 켜기"}</BusyButton>
              {bar.is_owner && (bar.family_size > 1 || app.shared) && (
                <BusyButton className="menu-item" data-app-share={share ? "true" : "false"} busy={busy === "share"}
                  onClick={() => call("share", `${base}/share`, { shared: share }, [share
                    ? "가족 모두가 이 앱과 기록을 보고 쓸 수 있게 할까요?"
                    : "나만 보게 할까요? 가족이 적은 기록도 그대로 남지만 가족에게는 앱이 안 보여요."])}>
                  {app.shared ? "나만 쓰기로 바꾸기" : "가족과 같이 쓰기"}
                </BusyButton>
              )}
              <a className="menu-item" href={`/chat?say=${encodeURIComponent(bar.finish_say)}`}>마무리하기 (정리하고 보관)</a>
              <BusyButton className="menu-item menu-danger" data-app-status="archived" busy={busy === "archive"}
                onClick={() => call("archive", `${base}/status`, { status: "archived" }, ["이 앱을 보관할까요? 기록은 그대로 남고 설정에서 되살릴 수 있어요."])}>보관하기</BusyButton>
            </>
          )}
          {bar.is_owner && (
            <button type="button" className="menu-item menu-danger" data-purge-open="" onClick={() => sheet(() => openPurgeSheet(app, bar.purge_text))}>완전히 지우기</button>
          )}
          {(bar.family_size > 1 || app.shared) && (
            <p className="menu-note">{app.shared ? `가족과 같이 쓰는 앱${!bar.is_owner ? ` · ${bar.owner_name}이(가) 만들었어요` : ""}` : "나만 보는 앱"}</p>
          )}
          <ErrorLine text={errors.menu} />
        </div>
      </details>
    </header>
  );
}
