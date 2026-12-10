/* The cards under a reply: the questions asked before an app is made, the 기획서 (만들기), the
   proposals of a turn with their ticks (적용; 만들기 취소 for a proposed app) and what was applied.
   docs/impl/41-assistant-chat.md. The ticks and fields are the form's own (read when it is sent). */
import { Fragment, useState, type ReactNode } from "react";
import { Badge } from "../../../core/web/ui/badge";
import { api, go, toast, ui } from "../../../core/web/ui/life";
import { BusyButton, ErrorLine, has, messageOf, useBusy } from "../../../core/web/ui/page";
import { PreviewFrame } from "../../../tools/appkit/ui/frames";
import { useChat } from "./context";

const turnUrl = (id: any, what: string) => `/api/chat/${encodeURIComponent(id)}${what}`;
const PHOTO = <><Badge text="사진에서 읽음" kind="warn" /> </>;

/* ---- the questions asked before an app is made: they go back as one message ---- */

function clarifyText(form: HTMLFormElement, request: string): string {
  const lines = [request];
  form.querySelectorAll<HTMLElement>("[data-q]").forEach((q) => {
    const answers: string[] = [];
    if (q.dataset.kind === "text") {
      const box = q.querySelector<HTMLInputElement>("[data-q-text]");
      if (box && box.value.trim()) answers.push(box.value.trim());
    } else {
      q.querySelectorAll<HTMLInputElement>("input:checked").forEach((option) => answers.push(option.value));
    }
    lines.push(`- ${q.dataset.text} ${answers.length ? answers.join(", ") : "(넘김)"}`);
  });
  const extra = form.querySelector<HTMLInputElement>("[data-extra]");
  if (extra && extra.value.trim()) lines.push(`- 더 바라는 것: ${extra.value.trim()}`);
  return lines.join("\n").slice(0, 2000);
}

export function ClarifyCard({ t, bq }: { t: any; bq: any }) {
  const { say, refreshAtEnd } = useChat();
  const [error, setError] = useState("");
  const [busy, run] = useBusy();
  async function submit(event: any) {
    event.preventDefault();
    setError("");
    const message = clarifyText(event.currentTarget, bq.request);
    try {
      const sent = await run("send", () => api("POST", "/api/chat", { message }));
      if (sent !== undefined) refreshAtEnd();
    } catch (e) {
      setError(messageOf(e));
    }
  }
  return (
    <form className="card clarify" data-key={`turn-${t.id}-clarify`} data-clarify="" data-request={bq.request} onSubmit={submit}>
      {bq.questions.map((q: any, qi: number) => (
        <fieldset key={qi} className="clarify-q" data-q="" data-text={q.text} data-kind={q.kind}>
          <legend>{q.text}{q.kind === "multi" && <> <span className="meta-text">(여러 개 골라도 돼요)</span></>}</legend>
          {q.kind === "text" ? (
            <input type="text" maxLength={100} aria-label={q.text} data-q-text="" />
          ) : (
            <div className="chips">
              {q.options.map((o: string, oi: number) => (
                <label key={oi} className="pick">
                  <input type={q.kind === "multi" ? "checkbox" : "radio"} name={`q${t.id}-${qi}`} value={o} /><span>{o}</span>
                </label>
              ))}
            </div>
          )}
        </fieldset>
      ))}
      <label className="label" htmlFor={`extra-${t.id}`}>더 바라는 것 <span className="meta-text">(없으면 비워 두기)</span></label>
      <input id={`extra-${t.id}`} type="text" maxLength={300} data-extra="" />
      <ErrorLine text={error} />
      <div className="actions">
        <BusyButton type="submit" className="btn btn-primary" busy={busy === "send"} busyLabel="보내는 중…">
          {bq.round && bq.round < bq.rounds ? "답하기" : "이걸로 기획하기"}
        </BusyButton>
        <button type="button" className="btn btn-quiet" data-resend="이대로 만들어 줘" onClick={() => say("이대로 만들어 줘", true)}>그만 묻고 기획하기</button>
      </div>
      {bq.round ? <p className="meta-text">묻기 {bq.round}/{bq.rounds}</p> : null}
    </form>
  );
}

/* ---- 기획서: 만들기 starts a turn that makes the app ---- */

export function PlanCard({ t, bp, built }: { t: any; bp: any; built: boolean }) {
  const { say, refreshAtEnd } = useChat();
  const [error, setError] = useState("");
  const [busy, run] = useBusy();
  async function build() {
    setError("");
    try {
      const started = await run("build", () => api("POST", turnUrl(t.id, "/plan/build")));
      if (started !== undefined) refreshAtEnd();
    } catch (e) {
      setError(messageOf(e));
    }
  }
  const spec = bp.spec;
  return (
    <div className={`card plan-card accent-${spec.color || "green"}`} id={`plan-${t.id}`} data-key={`plan-${t.id}`}>
      <p className="eyebrow">기획서</p>
      <div className="build-head">
        <span className="build-icon" aria-hidden="true">{spec.icon}</span>
        <div><strong>{spec.name}</strong>{spec.description && <p className="meta-text">{spec.description}</p>}</div>
      </div>
      {has(bp.features) && (
        <>
          <h3 className="label">할 수 있는 것</h3>
          <ul className="plan-list">{bp.features.map((f: string, i: number) => <li key={i}>{f}</li>)}</ul>
        </>
      )}
      <h3 className="label">기록하는 것과 자동으로 하는 것</h3>
      <ul className="plan-list">{(bp.summary || []).map((line: string, i: number) => <li key={i}>{line}</li>)}</ul>
      {has(spec.accounts) && (
        <p className="notice">만든 뒤 {spec.accounts.map((a: any) => a.label).join(", ")}을(를) 넣어야 해요. 값은 life 서버에만 저장되고 화면·채팅·AI에는 보이지 않아요.</p>
      )}
      {has(bp.seed) && <p className="meta-text">흔히 챙기는 항목 {bp.seed.length}건을 미리 채워 둘 수 있어요.</p>}
      {built ? (
        <p className="note">이 기획서로 만들기 시작했어요.</p>
      ) : (
        <>
          <ErrorLine text={error} />
          <div className="actions">
            <BusyButton className="btn btn-primary" data-plan-build="" data-turn-id={t.id} busy={busy === "build"} busyLabel="시작하는 중…" onClick={build}>만들기</BusyButton>
            <button type="button" className="btn" data-say={`${spec.name} 기획서에서 이렇게 바꿔줘: `} onClick={() => say(`${spec.name} 기획서에서 이렇게 바꿔줘: `)}>고칠 점 말하기</button>
          </div>
          <p className="meta-text">만들기를 누르면 {has(spec.jobs) || has(spec.actions) ? "서버 코드를 짜서 진짜로 시험 실행해 보고, " : ""}화면까지 만들어 미리보기로 보여 드려요. 몇 분 걸려요.</p>
        </>
      )}
    </div>
  );
}

/* ---- the proposals of a turn ---- */

/* what the ticks ask for (the body of POST /api/chat/<turn>/apply); `unnamed`: the box of a ticked
   action that wants its name typed, when the name is not there */
function ticked(form: HTMLFormElement, build: boolean) {
  const body: any = { fields: [], questions: [], records: [], actions: [], build, seed: false, finish: false };
  let unnamed: HTMLInputElement | null = null;
  form.querySelectorAll<HTMLInputElement>("input[type=checkbox]:checked").forEach((box) => {
    const kind = box.dataset.kind;
    if (kind === "field") body.fields.push(box.value);
    else if (kind === "question") body.questions.push(Number(box.value));
    else if (kind === "record") body.records.push(Number(box.value));
    else if (kind === "seed") body.seed = true;
    else if (kind === "finish") body.finish = true;
    else if (kind === "action") {
      const pick: any = { index: Number(box.value) };
      const typed = form.querySelector<HTMLInputElement>(`[data-action-typed="${box.value}"]`);
      if (typed) {
        pick.typed = typed.value.trim();
        if (pick.typed !== typed.dataset.typeName) unnamed = unnamed || typed;
      }
      body.actions.push(pick);
    }
  });
  const shared = form.querySelector<HTMLInputElement>("input[data-kind=shared]");
  if (shared) body.shared = shared.checked;
  return { body, unnamed: unnamed as HTMLInputElement | null };
}

function copy(field: HTMLInputElement) {
  const byHand = () => {
    field.select();
    toast("길게 눌러 복사해 주세요.");
  };
  if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(field.value).then(() => toast("복사했어요."), byHand);
  else byHand();
}

/* what an action said for this one time (an invitation link): the server keeps none of it, so each is
   shown now in a sheet with 복사 before the page goes on; a path of life as a whole address */
function showOnce(rows: any[]): Promise<void> {
  let chain = Promise.resolve();
  for (const row of rows) {
    if (!row.ok || !row.once) continue;
    chain = chain.then(() => {
      const body = document.createElement("div");
      const note = document.createElement("p");
      note.textContent = "지금 한 번만 보여 드려요. 닫으면 다시 볼 수 없으니 복사해 두세요.";
      const field = document.createElement("input");
      field.type = "text";
      field.readOnly = true;
      field.value = row.once.charAt(0) === "/" ? location.origin + row.once : row.once;
      field.setAttribute("aria-label", row.label);
      body.append(note, field);
      return ui().sheet({
        title: row.label,
        body,
        actions: [{ label: "닫기" }, { label: "복사", kind: "btn-primary", onClick: () => { copy(field); return false; } }],
      }).closed;
    });
  }
  return chain;
}

const cells = (display: any[], arrow: boolean) =>
  display.map((cell: any[], i: number) => (
    <Fragment key={i}>{arrow ? `${cell[0]} ${cell[1]} → ${cell[2]}` : `${cell[0]} ${cell[1]}`}{i < display.length - 1 ? ", " : ""}</Fragment>
  ));

function Record({ rec, index }: { rec: any; index: number }) {
  const where = rec.app_name + (rec.collection_label && rec.collection_label !== "기록" ? ` · ${rec.collection_label}` : "");
  const photo = rec.from_photo ? PHOTO : null;
  let span: ReactNode;
  if (rec.action === "change") {
    span = <span>{photo}<strong>{where} 기록 고치기</strong> {rec.title}: {cells(rec.display || [], true)} <span className="quote">“{rec.quote}”</span></span>;
  } else if (rec.action === "remove") {
    span = (
      <span>{photo}<strong className="menu-danger">{where} 기록 지우기</strong> {rec.title}
        {has(rec.display) && <> ({cells(rec.display, false)})</>} <span className="quote">“{rec.quote}”</span></span>
    );
  } else {
    span = <span>{photo}<strong>{where}에 기록</strong> {cells(rec.display || [], false)} <span className="quote">“{rec.quote}”</span></span>;
  }
  return <label className="check"><input type="checkbox" defaultChecked data-kind="record" value={index} />{span}</label>;
}

function FinishHead({ fi }: { fi: any }) {
  return (
    <>
      <div className={`build-head accent-${fi.color || "green"}`}>
        <span className="build-icon" aria-hidden="true">{fi.icon}</span>
        <div><strong>{fi.title}</strong> <span className="badge">마무리</span><p className="meta-text">{fi.app_name}</p></div>
      </div>
      {fi.summary && <p>{fi.summary}</p>}
      {(fi.facts || []).map((f: any[], i: number) => <p key={i} className="kv"><span>{f[0]}</span>{f[1]}</p>)}
      {has(fi.highlights) && <ul>{fi.highlights.map((h: string, i: number) => <li key={i}>{h}</li>)}</ul>}
      <label className="check"><input type="checkbox" defaultChecked data-kind="finish" value="1" />
        <span>이 정리를 남기고 앱을 보관하기 <span className="meta-text">(기록은 그대로 있고, 언제든 되살릴 수 있어요)</span></span></label>
    </>
  );
}

function BuildPart({ t, b }: { t: any; b: any }) {
  const { data } = useChat();
  const spec = b.spec;
  return (
    <>
      <div className={`build-head accent-${spec.color || "green"}`}>
        <span className="build-icon" aria-hidden="true">{spec.icon}</span>
        <div>
          <strong>{spec.name}</strong> <span className="badge">{b.app_id ? "고치기" : "새 앱"}</span>
          {spec.description && <p className="meta-text">{spec.description}</p>}
        </div>
      </div>
      {b.screen ? (
        <PreviewFrame turnId={t.id} name={spec.name} sandbox={data.frame_sandbox} seed={b.seed || []}
          collections={(spec.collections || []).map((c: any) => c.key)} />
      ) : (
        <p className="notice">화면은 만들지 못했어요{b.screen_error ? ` (${b.screen_error})` : ""}. {b.app_id ? "설계만 바꾸고 화면은 그대로 둘 수 있어요" : "기록 목록 화면으로 먼저 만들 수 있어요"}. 나중에 "{spec.name} 화면 다시 만들어줘"라고 하면 돼요.</p>
      )}
      {(has(b.code_tests) || b.code_error) && (
        <div className="code-tests">
          <p className="label">시험 실행{b.code_error ? <> <span className="badge badge-warn">다 되지 않았어요</span></> : <> <span className="badge badge-ok">모두 됐어요</span></>}</p>
          <ul className="plan-list">
            {(b.code_tests || []).map((ct: any, i: number) => (
              <li key={i}>{ct.ok ? "✅" : "⚠️"} {ct.kind} ‘{ct.label}’
                {ct.ok ? (
                  <>{Object.entries(ct.records || {}).map(([k, n]) => ` · ${k} ${n}건`).join("")}
                    {has(ct.notifications) ? ` · 알림 ${ct.notifications.length}개 (${ct.notifications.join(", ")})` : ""}</>
                ) : ` · ${ct.error}`}
                {has(ct.logs) && <details className="fold"><summary>기록 보기</summary><pre className="stats">{ct.logs.join("\n")}</pre></details>}
              </li>
            ))}
          </ul>
          {b.code_error && !has(b.code_tests) && <p className="notice">{b.code_error}</p>}
          <p className="meta-text">시험 실행은 진짜 사이트에 요청하지만 기록은 저장하지 않고 알림도 보내지 않아요.</p>
        </div>
      )}
      <details className="fold">
        <summary>기록하는 것</summary>
        <ul className="plain">{(b.summary || []).map((line: string, i: number) => <li key={i}>{line}</li>)}</ul>
      </details>
      {has(b.dropped) && <p className="notice">빠지는 칸: {b.dropped.join(", ")}. 이미 적은 값은 지우지 않고 보이지만 않아요.</p>}
      {has(b.seed) && (
        <label className="check"><input type="checkbox" defaultChecked data-kind="seed" value="1" />
          <span>흔히 챙기는 항목 {b.seed.length}건을 미리 채워 두기</span></label>
      )}
      {!b.app_id && data.family_size > 1 && (
        <label className="check"><input type="checkbox" data-kind="shared" value="1" defaultChecked={!!b.shared} />
          <span>가족과 같이 쓰기 <span className="meta-text">(끄면 나만 봐요. 나중에 앱 메뉴에서 바꿀 수 있어요)</span></span></label>
      )}
    </>
  );
}

export function ProposalCard({ t, r, acts }: { t: any; r: any; acts: any[] }) {
  const { say, refreshAtEnd } = useChat();
  const [error, setError] = useState("");
  const [busy, run] = useBusy();
  const runnable = acts.filter((ac) => !("screen_only" in ac));
  const values = r.values || [];
  const anyPick = has(values) || has(r.answers) || has(r.records) || runnable.length > 0;
  const b = r.build;
  const needsAccounts = b && has(b.spec.accounts) && !b.app_id;

  async function submit(event: any) {
    event.preventDefault();
    setError("");
    const chosen = ticked(event.currentTarget, !!b);
    if (chosen.unnamed) { /* counted only when the name matches; the server checks it again */
      setError(`'${chosen.unnamed.dataset.typeName}'을(를) 그대로 적어야 할 수 있어요. 하지 않으려면 표시를 꺼 주세요.`);
      chosen.unnamed.focus();
      return;
    }
    let result: any;
    try {
      result = await run("apply", () => api("POST", turnUrl(t.id, "/apply"), chosen.body));
    } catch (e) {
      setError(messageOf(e));
      return;
    }
    if (result === undefined) return;
    result = result || {};
    await showOnce(result.actions || []);
    if (result.app_id && chosen.body.build) go(`/apps/${encodeURIComponent(result.app_id)}${needsAccounts ? "#accounts" : ""}`);
    else if (result.finished) go(`/apps/${encodeURIComponent(result.finished)}`);
    else refreshAtEnd(); /* the turn then says, for each action card, whether it was done */
  }

  async function discard() {
    const what = b.app_id ? "고치기" : "만들기";
    if (!(await ui().confirm("미리보기도 지워져요. 다시 만들려면 채팅으로 다시 말하면 돼요.",
      { title: `${b.spec.name || "앱"} ${what}를 취소할까요?`, ok: `${what} 취소`, cancel: "그대로 두기", danger: true }))) return;
    setError("");
    try {
      const dropped = await run("discard", () => api("POST", turnUrl(t.id, "/discard")));
      if (dropped !== undefined) refreshAtEnd();
    } catch (e) {
      setError(messageOf(e));
    }
  }

  const finishValues = r.finish && values.some((v: any) => v.source === "finish");
  const fromPhoto = [...values, ...(r.answers || []), ...(r.records || [])].some((x: any) => "from_photo" in x);
  const label = b ? (b.app_id ? "이대로 고치기" : "이대로 만들기") : r.finish && !anyPick ? "이대로 마무리하기" : "적용";
  return (
    <form className={`card proposal${b ? " build-card" : ""}`} id={`turn-${t.id}`} data-key={`turn-${t.id}`} data-apply="" data-turn-id={t.id}
      data-build={b ? "" : undefined} data-needs-accounts={needsAccounts ? "" : undefined} onSubmit={submit}>
      {r.finish && <FinishHead fi={r.finish} />}
      {b && <BuildPart t={t} b={b} />}
      {anyPick && (
        <p className="card-why">고른 것만 적용돼요.{finishValues ? " 마무리로 바뀐 내 정보를 넣으면 그 값에 기대는 혜택이 다시 판정할 항목으로 잡혀요." : ""}</p>
      )}
      {fromPhoto && <p className="notice"><Badge text="사진에서 읽음" kind="warn" /> 표시는 사진에서 읽은 거라 글자와 대조하지 못했어요. 숫자와 날짜가 맞는지 보고 적용해 주세요.</p>}
      {values.map((v: any, i: number) => (
        <label key={`v${i}`} className="check"><input type="checkbox" defaultChecked data-kind="field" value={v.field} />
          <span>{v.source === "finish" && <><span className="badge">마무리</span> </>}{v.from_photo && PHOTO}<strong>{v.label}</strong>: {v.display}
            {v.current && <> <span className="meta-text">(지금: {v.current})</span></>} <span className="quote">“{v.quote}”</span></span></label>
      ))}
      {(r.answers || []).map((a: any, i: number) => (
        <label key={`a${i}`} className="check"><input type="checkbox" defaultChecked data-kind="question" value={a.question_id} />
          <span>{a.from_photo && PHOTO}<strong>질문</strong> {a.question}<br />답: {a.answer} <span className="quote">“{a.quote}”</span></span></label>
      ))}
      {(r.records || []).map((rec: any, i: number) => <Record key={`r${i}`} rec={rec} index={i} />)}
      {acts.map((ac: any, i: number) => ac.screen_only ? null : (
        <Fragment key={`c${i}`}>
          <label className="check"><input type="checkbox" defaultChecked data-kind="action" value={i} />
            <span><strong className={ac.confirm === "type_name" ? "menu-danger" : undefined}>{ac.label}</strong>{ac.text && ac.text !== ac.label && <><br />{ac.text}</>}</span></label>
          {ac.confirm === "type_name" && (
            <>
              <label className="label" htmlFor={`act-${t.id}-${i}`}>하려면 <strong>{ac.type}</strong>을(를) 그대로 적어 주세요</label>
              <input id={`act-${t.id}-${i}`} type="text" maxLength={100} autoComplete="off" data-action-typed={i} data-type-name={ac.type} />
            </>
          )}
        </Fragment>
      ))}
      <ErrorLine text={error} />
      <div className="actions">
        <BusyButton type="submit" className="btn btn-primary" busy={busy === "apply"} busyLabel={b ? "만드는 중…" : "적용하는 중…"}>{label}</BusyButton>
        {b && (
          <>
            <button type="button" className="btn" data-say={`${b.spec.name} 이렇게 바꿔줘: `} onClick={() => say(`${b.spec.name} 이렇게 바꿔줘: `)}>다시 말하기</button>
            <BusyButton className="btn btn-quiet menu-danger" data-discard="" data-name={b.spec.name} data-change={b.app_id ? "1" : ""}
              busy={busy === "discard"} busyLabel="취소하는 중…" onClick={discard}>{b.app_id ? "고치기 취소" : "만들기 취소"}</BusyButton>
          </>
        )}
      </div>
    </form>
  );
}

export function AppliedNotes({ t, acts }: { t: any; acts: any[] }) {
  const { data } = useChat();
  const ap = t.applied;
  const done = (ap.actions || []).filter((a: any) => a.ok).length;
  const n = (list: any) => (list || []).length;
  const nothing = !(has(ap.fields) || has(ap.questions) || has(ap.records) || has(ap.changed) || has(ap.removed) || ap.app_id || ap.finished || done);
  const name = (id: any) => data.app_names[id] || "앱";
  return (
    <>
      <p className="note" data-key={`turn-${t.id}-applied`}>적용했어요:
        {has(ap.fields) && ` 프로필 ${n(ap.fields)}개`}
        {has(ap.questions) && ` 질문 답 ${n(ap.questions)}개`}
        {has(ap.records) && ` 기록 ${n(ap.records)}건`}
        {has(ap.changed) && ` 기록 고침 ${n(ap.changed)}건`}
        {has(ap.removed) && ` 기록 지움 ${n(ap.removed)}건`}
        {ap.seeded ? ` 미리 채운 기록 ${ap.seeded}건` : ""}
        {ap.app_id && <> <a href={`/apps/${ap.app_id}`}>{name(ap.app_id)} 열기</a></>}
        {ap.finished && <> <a href={`/apps/${ap.finished}`}>{name(ap.finished)}</a> 마무리</>}
        {done ? ` 그 밖의 일 ${done}건` : ""}
        {nothing && ` ${has(ap.actions) ? "된 것이 없어요" : "고른 것이 없었어요"}`}
      </p>
      {acts.map((ac: any, i: number) => {
        if (ac.screen_only) return null;
        const d = (ap.actions || []).find((a: any) => a.index === i);
        return (
          <p key={i} className="note" data-key={`turn-${t.id}-action-done-${i}`} data-action-done={ac.key}>{ac.label}: {
            !d ? "고르지 않아서 하지 않았어요." : d.ok ? <>{d.text || "했어요."}{d.url && <> <a href={d.url}>열어 보기</a></>}</> : `하지 못했어요. ${d.error}`
          }</p>
        );
      })}
    </>
  );
}
