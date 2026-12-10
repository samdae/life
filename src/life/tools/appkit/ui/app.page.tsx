/* An app's basic screen (/apps/<id> before it has a screen of its own, ?view=basic, &edit=<record>):
   one card per collection with its form (a new record, the record being edited, or the one record of a
   single collection) and its records; a total offered to the profile; an archived app brought back or
   deleted; what the app records. The server's data: routes.app_page. */
import { useState } from "react";
import { kdatetime } from "../../../core/web/ui/fmt";
import { api, confirm, go } from "../../../core/web/ui/life";
import { BusyButton, definePage, ErrorLine, has, messageOf, useBusy } from "../../../core/web/ui/page";
import { AppBar, appApi, usePanels } from "./appbar";

type Raw = string | boolean | null;

const start = (form: any[]): Record<string, Raw> =>
  Object.fromEntries(form.map((f) => [f.key, f.type === "bool" ? (f.value === true || f.value === false ? f.value : null) : f.text || ""]));

function read(type: string, raw: Raw): any {
  if (type === "bool") return raw === true || raw === false ? raw : null;
  const text = String(raw || "").trim();
  if (!text) return null;
  if (type === "number" || type === "money") {
    const n = Number(text.replace(/,/g, ""));
    return isNaN(n) ? text : n;
  }
  return text;
}

function Field({ f, fid, raw, set }: { f: any; fid: string; raw: Raw; set: (raw: Raw) => void }) {
  const star = f.required ? " *" : "";
  if (f.type === "bool") {
    return (
      <fieldset className="choice-row">
        <legend>{f.label}{star}</legend>
        <div className="segmented">
          <label><input type="radio" name={fid} value="true" checked={raw === true} onChange={() => set(true)} /><span>예</span></label>
          <label><input type="radio" name={fid} value="false" checked={raw === false} onChange={() => set(false)} /><span>아니오</span></label>
        </div>
      </fieldset>
    );
  }
  const text = String(raw ?? "");
  const change = (e: any) => set(e.target.value);
  let input;
  if (f.type === "choice") {
    input = (
      <select id={fid} value={text} onChange={change}>
        <option value="">고르기</option>
        {(f.options || []).map((o: string) => <option key={o} value={o}>{o}</option>)}
      </select>
    );
  } else if (f.type === "longtext") {
    input = <textarea id={fid} rows={4} maxLength={4000} value={text} onChange={change} />;
  } else if (f.type === "date" || f.type === "time") {
    input = <input id={fid} type={f.type} value={text} onChange={change} />;
  } else if (f.type === "number" || f.type === "money") {
    input = <input id={fid} type="text" inputMode="decimal" autoComplete="off" value={text} onChange={change} />;
  } else {
    input = <input id={fid} type="text" maxLength={200} autoComplete="off" value={text} onChange={change} />;
  }
  return (
    <>
      <label className="label" htmlFor={fid}>{f.label}{f.unit && <> <span className="unit">({f.unit})</span></>}{star}</label>
      {input}
    </>
  );
}

/* One form of a collection: a new record, the record being edited (recordId), or the one record of a
   single collection (which sends null to empty a field). Saved, the basic screen again. */
function RecordForm({ appId, s, recordId }: { appId: number; s: any; recordId?: number }) {
  const [raws, setRaws] = useState(() => start(s.form));
  const [error, setError] = useState("");
  const [busy, run] = useBusy();
  async function save(e: React.FormEvent) {
    e.preventDefault();
    const values: Record<string, any> = {};
    for (const f of s.form) {
      const v = read(f.type, raws[f.key]);
      if (v !== null || s.single) values[f.key] = v;
    }
    let url = `${appApi(appId)}/records`;
    let body: any = { collection: s.key, values };
    if (s.single) {
      url = `${appApi(appId)}/single/${encodeURIComponent(s.key)}`;
      body = { values };
    } else if (recordId) {
      url += `/${encodeURIComponent(recordId)}`;
      body = { values };
    }
    setError("");
    let ok = false;
    await run("save", async () => {
      try {
        await api("POST", url, body);
        ok = true;
      } catch (err) {
        setError(messageOf(err));
      }
    });
    if (!ok) return;
    if (!s.single && !recordId) setRaws(start(s.form)); /* the next record starts empty */
    go(`/apps/${appId}?view=basic`);
  }
  return (
    <form className="rec-form" data-record-form="" data-app-id={appId} data-collection={s.key} data-record-id={recordId || undefined}
      data-single={s.single ? "" : undefined} noValidate onSubmit={save}>
      {s.form.map((f: any) => (
        <div key={f.key} className="field" data-rec-field="" data-key={f.key} data-type={f.type}>
          <Field f={f} fid={`rec-${s.key}-${f.key}`} raw={raws[f.key]} set={(raw) => setRaws((r) => ({ ...r, [f.key]: raw }))} />
        </div>
      ))}
      <ErrorLine text={error} />
      <div className="actions">
        <BusyButton type="submit" className="btn btn-primary" busy={busy === "save"} busyLabel="저장하는 중…">저장</BusyButton>
        {recordId && <a className="btn" href={`/apps/${appId}?view=basic`}>취소</a>}
      </div>
    </form>
  );
}

/* an archived app: delete it (its records stay for the chat; settings can restore or purge) */
function DeleteApp({ app, count }: { app: any; count: number }) {
  const [busy, run] = useBusy();
  const [error, setError] = useState("");
  async function remove() {
    if (!(await confirm("이 앱을 지울까요? 기록은 남아서 채팅에서 찾을 수 있고, 설정 > 지운 앱에서 되살릴 수 있어요.",
      { ok: "지우기", danger: true }))) return;
    setError("");
    let ok = false;
    await run("delete", async () => {
      try {
        await api("POST", `${appApi(app.id)}/delete`);
        ok = true;
      } catch (e) {
        setError(messageOf(e));
      }
    });
    if (ok) go("/apps");
  }
  return (
    <details className="card fold danger-zone">
      <summary>앱 지우기</summary>
      <div data-app-delete="" data-app-id={app.id}>
        <p>이 앱을 보관함과 모든 목록에서 없애요. 기록 {count}건은 남아서 채팅에서 물어보면 찾아 답해요. 설정 &gt; 지운 앱에서 되살리거나, 기록까지 완전히 지울 수 있어요.</p>
        <ErrorLine text={error} />
        <BusyButton className="btn btn-danger" data-app-delete-button="" busy={busy === "delete"} busyLabel="지우는 중…" onClick={remove}>앱 지우기</BusyButton>
      </div>
    </details>
  );
}

function Archived({ data, panels }: { data: any; panels: ReturnType<typeof usePanels> }) {
  const app = data.bar.app;
  const sm = data.summary || {};
  return (
    <>
      {data.finished_at && (
        <section className="card" aria-labelledby="h-summary">
          <h2 id="h-summary">{sm.title || "정리"}</h2>
          <p className="meta-text">{kdatetime(data.finished_at)}에 마무리했어요.</p>
          {sm.summary && <p>{sm.summary}</p>}
          {(sm.facts || []).map((f: any[], i: number) => <p key={i} className="kv"><span>{f[0]}</span>{f[1]}</p>)}
          {has(sm.highlights) && <ul>{sm.highlights.map((h: string, i: number) => <li key={i}>{h}</li>)}</ul>}
        </section>
      )}
      <div className="notice" data-app-panel="" data-app-id={app.id}>
        <p>{data.finished_at ? "마무리한" : "보관한"} 앱이에요. 기록은 그대로 있고 채팅에서 물어볼 수 있어요. 되살리면 앱 서랍에 다시 보이고 기록할 수 있어요.</p>
        <BusyButton className="btn btn-primary" data-app-status="active" busy={panels.busy === "restore"}
          onClick={() => panels.call("restore", "restore", `${appApi(app.id)}/status`, { status: "active" })}>되살리기</BusyButton>
        <ErrorLine text={panels.errors.restore} />
      </div>
      {data.bar.is_owner && <DeleteApp app={app} count={data.count} />}
    </>
  );
}

function Section({ data, s, panels }: { data: any; s: any; panels: ReturnType<typeof usePanels> }) {
  const app = data.bar.app;
  const active = app.status === "active";
  const panel = `rows-${s.key}`;
  return (
    <section className="card" aria-label={s.label}>
      <h2>{s.label}{!s.single && <> <span className="count">{s.rows.length + s.more}</span></>}</h2>
      {active && (s.editing ? (
        <>
          <h3>기록 고치기</h3>
          <RecordForm key={`edit-${s.editing.id}`} appId={app.id} s={s} recordId={s.editing.id} />
        </>
      ) : s.single ? <RecordForm key={`single-${JSON.stringify(s.form)}`} appId={app.id} s={s} />
        : s.fed_by ? <p className="meta-text">자동 작업이 채우는 기록이에요.</p> : (
          <details className="fold add-fold" open={!s.rows.length || undefined}>
            <summary>새 기록</summary>
            <RecordForm key="new" appId={app.id} s={s} />
          </details>
        ))}
      {!s.single && (
        <>
          {!s.rows.length && <p className="card-why">아직 기록이 없어요.</p>}
          <div data-app-panel="" data-app-id={app.id}>
            {s.rows.map((row: any) => (
              <div key={row.id} className="rec-row" data-key={row.id}>
                {row.cells.map((cell: any[], i: number) => <span key={i} className="rec-cell"><span>{cell[0]}</span>{cell[1]}</span>)}
                {row.by && <span className="rec-cell rec-by"><span>적은 사람</span>{row.by}</span>}
                {active && (
                  <span className="rec-actions">
                    <a className="btn btn-quiet" href={`/apps/${app.id}?view=basic&edit=${row.id}`}>고치기</a>
                    <BusyButton className="btn btn-quiet" data-record-delete={row.id} busy={panels.busy === `delete-${row.id}`}
                      onClick={() => panels.call(panel, `delete-${row.id}`, `${appApi(app.id)}/records/${encodeURIComponent(row.id)}/delete`,
                        undefined, ["이 기록을 지울까요? 되돌릴 수 없어요.", { ok: "지우기", danger: true }])}>지우기</BusyButton>
                  </span>
                )}
              </div>
            ))}
            {s.more > 0 && <p className="note">오래된 기록 {s.more}건은 줄였어요.</p>}
            <ErrorLine text={panels.errors[panel]} />
          </div>
        </>
      )}
    </section>
  );
}

function App({ data }: { data: any }) {
  const panels = usePanels();
  const bar = data.bar;
  const app = bar.app;
  const active = app.status === "active";
  return (
    <>
      <AppBar bar={bar} panels={panels} />
      <div className={`app-basic accent-${bar.color}`}>
        <p className="sub">기본 화면이에요 · 기록 {data.count}건{bar.has_screen && active && <> · <a href={`/apps/${app.id}`}>앱 화면으로</a></>}</p>

        {app.status === "archived" ? <Archived data={data} panels={panels} /> : (
          <>
            {!bar.has_screen && (
              <div className="notice">
                <p>이 앱은 아직 자기 화면이 없어서 기록 목록으로 보여요.</p>
                <a className="btn btn-primary" href={`/chat?say=${encodeURIComponent(`${app.name} 앱 화면 만들어줘`)}`}>앱 화면 만들기</a>
              </div>
            )}
            {data.links.map((l: any) => (
              <div key={l.index} className="notice" data-app-panel="" data-app-id={app.id} data-key={`link-${l.index}`}>
                <p>{l.what}가 <strong>{l.total_text}</strong>이에요. 프로필 &lsquo;{l.label}&rsquo;(지금: {l.current || "모름"})에 넣을까요? 넣으면 이 값에 기대는 판정만 다시 해요.</p>
                <BusyButton className="btn btn-primary" data-app-link={l.index} busy={panels.busy === `link-${l.index}`}
                  onClick={() => panels.call(`link-${l.index}`, `link-${l.index}`, `${appApi(app.id)}/links/${encodeURIComponent(l.index)}`)}>프로필에 넣기</BusyButton>
                <ErrorLine text={panels.errors[`link-${l.index}`]} />
              </div>
            ))}
          </>
        )}

        {data.sections.map((s: any) => <Section key={s.key} data={data} s={s} panels={panels} />)}

        <section className="card" aria-labelledby="h-design">
          <details className="fold">
            <summary id="h-design">기록하는 것</summary>
            <ul className="plain">{data.describe.map((line: string, i: number) => <li key={i}>{line}</li>)}</ul>
            <p className="hint">바꾸려면 채팅에 "{app.name}에 ○○ 칸 넣어줘"처럼 말해 주세요.</p>
          </details>
        </section>
      </div>
    </>
  );
}

definePage("app", App);
