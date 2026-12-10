/* The cards of 설정 this domain owns: 화면 테마, 알림, AI 모델 (the admin), 모델 사용량 (the admin), life 정보. */
import { Fragment, useEffect, useState } from "react";
import { ktokens } from "../../../core/web/ui/fmt";
import { api, push as devicePush, refresh, toast } from "../../../core/web/ui/life";
import { BusyButton, ErrorLine, has, messageOf, useBusy } from "../../../core/web/ui/page";
import { defineSection, useChoice } from "../../../core/web/ui/sections";

/* ---- 화면 테마: saved for every device; the shell then brings the new look to the page ---- */
const THEMES: [string, string][] = [["system", "시스템"], ["light", "밝게"], ["dark", "어둡게"]];

function Theme({ data }: { data: any }) {
  const [theme, setTheme] = useChoice<string>(data.theme);
  const [error, setError] = useState("");
  async function choose(value: string) {
    setTheme(value);
    setError("");
    try {
      await api("POST", "/api/prefs/theme", { value });
    } catch (e) {
      setError(messageOf(e));
      return;
    }
    refresh();
  }
  return (
    <section className="card" id="theme" aria-labelledby="h-theme" data-theme-panel="">
      <h2 id="h-theme">화면 테마</h2>
      <p className="card-why">밝게, 어둡게, 또는 휴대폰 설정을 따라가요. 내가 만든 앱 화면도 같이 바뀌어요.</p>
      <fieldset>
        <legend className="sr-only">화면 테마</legend>
        <div className="segmented">
          {THEMES.map(([value, label]) => (
            <label key={value}><input type="radio" name="theme" value={value} checked={theme === value} onChange={() => choose(value)} /><span>{label}</span></label>
          ))}
        </div>
      </fieldset>
      <ErrorLine text={error} />
    </section>
  );
}

/* ---- 알림: what this device does, which only the browser knows ---- */
const PUSH_SAYS: Record<string, string> = {
  none: "이 브라우저에서는 알림을 쓸 수 없어요.",
  denied: "알림이 차단되어 있어요. 브라우저나 기기 설정에서 허용해 주세요.",
  on: "이 기기에서 알림이 켜져 있어요.",
  off: "이 기기에서 알림이 꺼져 있어요.",
};

async function readPush(): Promise<string> {
  const push = devicePush();
  if (!push.supported()) return "none";
  if (Notification.permission === "denied") return "denied";
  let subscription = null;
  try {
    subscription = await push.current();
  } catch (e) {
    subscription = null;
  }
  return subscription && Notification.permission === "granted" ? "on" : "off";
}

function Push({ data }: { data: any }) {
  const [state, setState] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [busy, run] = useBusy();
  useEffect(() => {
    let live = true;
    readPush().then((s) => { if (live) setState(s); });
    return () => { live = false; };
  }, []);
  async function work(key: string, task: () => Promise<void>) {
    setError("");
    await run(key, async () => {
      try {
        await task();
      } catch (e) {
        setError(messageOf(e));
      }
      setState(await readPush());
    });
  }
  const on = () => work("on", () => devicePush().subscribe());
  const off = () => work("off", () => devicePush().unsubscribe());
  const test = () => work("test", async () => {
    const result = await api("POST", "/api/push/test");
    if (result.sent) toast("테스트 알림을 보냈어요.");
    else if (result.removed) setError("만료된 구독을 지웠어요. 알림을 다시 켜 주세요.");
    else if (result.failed) setError("알림을 보내지 못했어요. 잠시 뒤에 다시 시도하세요.");
    else setError("등록된 기기가 없어요. 알림을 먼저 켜 주세요.");
  });
  return (
    <section className="card" id="push" aria-labelledby="h-push" data-push-panel="" data-subscriptions={data.subscriptions}>
      <h2 id="h-push">알림</h2>
      <p className="card-why">아침에 한 번, 할 일이나 확인할 혜택이 있는 날만 ‘오늘 브리핑’으로 무엇이 있는지 알려드려요. 월요일에는 앱별 진행 상황을 정리해 드려요.</p>
      <p className="status" data-push-status="" role="status">{state ? PUSH_SAYS[state] : "상태를 확인하는 중이에요."}</p>
      <p className="hint">아이폰은 Safari에서 ‘홈 화면에 추가’한 뒤 그 앱을 열어야 알림을 켤 수 있어요.</p>
      <div className="actions">
        <BusyButton className="btn btn-primary" data-push-on="" hidden={state !== null && state !== "off"} busy={busy === "on"} busyLabel="켜는 중…" onClick={on}>알림 켜기</BusyButton>
        <BusyButton className="btn" data-push-off="" hidden={state !== "on"} busy={busy === "off"} onClick={off}>알림 끄기</BusyButton>
        <BusyButton className="btn" data-push-test="" hidden={state !== "on"} busy={busy === "test"} busyLabel="보내는 중…" onClick={test}>테스트 보내기</BusyButton>
      </div>
      <ErrorLine text={error} />
    </section>
  );
}

/* ---- AI 모델 (the admin): a row is saved as soon as something in it changes ---- */
function rowOf(p: any): any {
  const row: any = { on: !!p.on, weight: p.weight == null ? "" : String(p.weight) };
  for (const t of p.tiers || []) {
    row[`${t.key}_model`] = t.model;
    if (t.efforts && t.efforts.length) row[`${t.key}_effort`] = t.effort;
  }
  return row;
}

function ModelRow({ p, save }: { p: any; save: (body: any) => void }) {
  const [row, setRow] = useChoice<any>(rowOf(p));
  function send(next: any) {
    const body: any = { provider: p.key, on: next.on };
    if (next.weight !== "") body.weight = parseInt(next.weight, 10);
    for (const name of ["high_model", "high_effort", "normal_model", "normal_effort"]) if (name in next) body[name] = next[name];
    save(body);
  }
  function change(name: string, value: any) {
    const next = { ...row, [name]: value };
    setRow(next);
    send(next);
  }
  /* the share is sent when it is left (or Enter), like a change event */
  function weightDone() {
    if (row.weight !== rowOf(p).weight) send(row);
  }
  return (
    <li className="list-row" data-model-provider={p.key} data-key={`models-${p.key}`}><div className="list-body">
      <label className="pick"><input type="checkbox" name="model_on" value={p.key} checked={row.on} onChange={(e) => change("on", e.target.checked)} /><span className="list-main">{p.label}</span></label>
      <span className="list-sub">{p.via} · {p.role}</span>
      {!p.ready && <span className="hint" data-model-howto="">아직 준비 안 됨: {p.how_to}</span>}
      {(p.last || []).map((line: string, i: number) => <span key={i} className="hint">{line}</span>)}
      <label className="label" htmlFor={`weight-${p.key}`}>비율</label>
      <input id={`weight-${p.key}`} type="number" inputMode="numeric" min="0" max="100" step="1" name="model_weight" value={row.weight}
        onChange={(e) => setRow({ ...row, weight: e.target.value })} onBlur={weightDone}
        onKeyDown={(e) => { if (e.key === "Enter") weightDone(); }} />
      {(p.tiers || []).map((t: any) => (
        <Fragment key={t.key}>
          <label className="label" htmlFor={`${t.key}-model-${p.key}`}>{t.label}</label>
          <select id={`${t.key}-model-${p.key}`} name={`${t.key}_model`} value={row[`${t.key}_model`]} onChange={(e) => change(`${t.key}_model`, e.target.value)}>
            {t.options.map((m: string) => <option key={m} value={m}>{m}</option>)}
          </select>
          {has(t.efforts) && (
            <select aria-label={`${t.label} 생각 깊이`} name={`${t.key}_effort`} value={row[`${t.key}_effort`]} onChange={(e) => change(`${t.key}_effort`, e.target.value)}>
              {t.efforts.map((x: string) => <option key={x} value={x}>생각 {x}</option>)}
            </select>
          )}
        </Fragment>
      ))}
    </div></li>
  );
}

function Models({ data }: { data: any }) {
  const [error, setError] = useState("");
  if (!has(data.model_setup)) return null;
  async function save(body: any) {
    setError("");
    try {
      await api("POST", "/api/settings/models", body);
    } catch (e) {
      setError(messageOf(e));
      return;
    }
    toast("바꿨어요.");
    refresh(); /* the shares and roles of every row follow */
  }
  return (
    <section className="card" id="models" aria-labelledby="h-models" data-models-panel="">
      <h2 id="h-models">AI 모델</h2>
      <p className="card-why">켜 둔 모델을 비율대로 번갈아 불러요. 한 곳이 실패하면 다른 곳으로 넘겨 다시 해요. 비율 0은 다른 곳이 실패할 때만 써요. 앱 만들기 같은 어려운 일은 고성능, 나머지는 일반 모델이 맡아요.</p>
      <ul className="rows">{data.model_setup.map((p: any) => <ModelRow key={p.key} p={p} save={save} />)}</ul>
      <div className="actions"><button type="button" className="btn" data-models-even="" onClick={() => save({ even: true })}>켜 둔 모델 고르게 돌려 쓰기</button></div>
      <ErrorLine text={error} />
    </section>
  );
}

/* ---- 모델 사용량 (the admin) ---- */
function Usage({ data }: { data: any }) {
  if (!has(data.model_usage)) return null;
  return (
    <section className="card" id="usage" aria-labelledby="h-usage" data-usage-panel="">
      <h2 id="h-usage">모델 사용량</h2>
      <ul className="rows">
        {data.model_usage.map((p: any) => (
          <li key={p.key} className="list-row" data-usage={p.key} data-key={`usage-${p.key}`}><div className="list-body">
            <span className="list-main">{p.label} <span className="meta-text">· {p.role}</span></span>
            <span className="list-sub">{p.periods.map((c: any, i: number) => (
              <span key={i}>{c.label} {c.calls}회 · {ktokens(c.tokens)} 토큰{p.key === "claude" ? ` · $${Number(c.usd || 0).toFixed(2)}` : ""}{i < p.periods.length - 1 && <br />}</span>
            ))}</span>
            <span className="hint">{p.paid_by}{has(p.models) ? ` · ${p.models.join(", ")}` : ""}</span>
          </div></li>
        ))}
      </ul>
    </section>
  );
}

function About() {
  return (
    <section className="card" aria-labelledby="h-about">
      <h2 id="h-about">life 정보</h2>
      <ul className="list">
        <li className="list-row"><a href="/settings/ui"><span className="list-main">UI 모음</span><span className="list-sub">life와 내가 만든 앱이 함께 쓰는 버튼, 카드, 달력 같은 부품들</span></a></li>
      </ul>
    </section>
  );
}

defineSection("settings", "theme", Theme);
defineSection("settings", "push", Push);
defineSection("settings", "models", Models);
defineSection("settings", "usage", Usage);
defineSection("settings", "about", About);
