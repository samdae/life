/* One turn of the chat: what was sent (files, words), the waiting box while it is answered, then the
   reply with what came with it (an ask's answer, errors, action links, the cards). */
import { Fragment } from "react";
import { Badge } from "../../../core/web/ui/badge";
import { emph, groupInt } from "../../../core/web/ui/fmt";
import { api, ui } from "../../../core/web/ui/life";
import { BusyButton, has, useBusy } from "../../../core/web/ui/page";
import { AppliedNotes, ClarifyCard, PlanCard, ProposalCard } from "./cards";
import { useChat } from "./context";

function Files({ t }: { t: any }) {
  return (
    <div className="bubble-files" data-key={`turn-${t.id}-files`}>
      {t.attachments.map((a: any) => {
        const url = `/api/chat/${t.id}/files/${a.n}`;
        if (a.gone) return <span key={a.n} className="file-chip is-gone" title="보관 기간이 지나 지웠어요">{a.kind === "image" ? "🖼️" : "📄"} {a.name}</span>;
        if (a.kind === "image") return <a key={a.n} className="chat-photo" href={url} target="_blank" rel="noopener"><img src={url} alt={a.name} loading="lazy" /></a>;
        return <a key={a.n} className="file-chip" href={url} target="_blank" rel="noopener">📄 {a.name}</a>;
      })}
    </div>
  );
}

/* An answer on its way: what it is doing, and for an app build how far it is (the bar creeps; the
   elapsed time is real). `live`: what the polling learned since the page was drawn. */
function Waiting({ t, live }: { t: any; live: any }) {
  const { data, refreshAtEnd } = useChat();
  const [busy, run] = useBusy();
  const st = (live && live.stage) || data.stages[t.id];
  const behind = data.behind.includes(t.id);
  const text = behind ? "앞 답이 끝나면 이어서 답할게요." : (live && live.progress) || t.progress || "생각하는 중이에요.";
  async function stop() {
    if (st && !(await ui().confirm("지금까지 만든 것은 남지 않아요.",
      { title: "앱 만들기를 멈출까요?", ok: "멈추기", cancel: "계속 만들기", danger: true }))) return;
    await run("stop", async () => {
      try {
        await api("POST", `/api/chat/${encodeURIComponent(t.id)}/stop`);
      } catch (e) {
        /* finished meanwhile: the refresh shows the answer */
      }
    });
    refreshAtEnd();
  }
  const pct = st ? st.percent : 0;
  return (
    <div className="bubble bubble-bot waiting-box" id={`turn-${t.id}`} data-key={`turn-${t.id}`} data-turn-wait="" data-turn-id={t.id}>
      <p className="waiting" role="status" data-turn-progress="">{text}</p>
      <div className="build-progress" data-build-progress="" hidden={!st}>
        <div className="build-bar" role="progressbar" aria-label="앱 만드는 진행" aria-valuemin={0} aria-valuemax={100}
          aria-valuenow={Math.round(pct)} data-percent={pct}><span style={{ width: `${pct}%` }} /></div>
        <div className="build-steps">
          {data.build_steps.map((s: string, i: number) => (
            <span key={i} className={`build-step${st && i < st.step ? " is-done" : st && i === st.step ? " is-now" : ""}`} data-step={i}>{i + 1}. {s}</span>
          ))}
          <span className="meta-text build-elapsed" data-build-elapsed="">{st ? st.elapsed_text || "" : ""}</span>
        </div>
      </div>
      <BusyButton className="btn btn-sm btn-quiet waiting-stop" data-turn-stop="" data-turn-id={t.id} busy={busy === "stop"} busyLabel="멈추는 중…" onClick={stop}>멈추기</BusyButton>
    </div>
  );
}

function Ask({ t, a }: { t: any; a: any }) {
  if (a.status === "queued" || a.status === "running") {
    return <div className="bubble bubble-bot waiting" role="status" data-key={`turn-${t.id}-ask`} data-ask-wait="" data-ask-id={a.id}>원문을 찾아 답을 만드는 중이에요. 1~2분 걸릴 수 있어요.</div>;
  }
  if (a.status === "done" && a.answer) {
    const cites = a.answer.citations || [];
    const ok = cites.filter((c: any) => c.verified);
    return (
      <div className="bubble bubble-bot" data-key={`turn-${t.id}-ask`}>
        {a.answer.uncertain && <div className="meta"><Badge text="확실하지 않아요" kind="warn" /></div>}
        <p className="prewrap">{emph(a.answer.answer)}</p>
        {cites.length > 0 && (
          <p className="meta-text">인용 {cites.length}개{ok.length < cites.length ? ` (원문에서 못 찾은 것 ${cites.length - ok.length}개)` : ""} · <a href={`/ask#ask-${a.id}`}>인용 보기</a></p>
        )}
      </div>
    );
  }
  return <div className="bubble bubble-error" role="alert" data-key={`turn-${t.id}-ask`}>{a.error || "답을 만들지 못했어요."}</div>;
}

function Reply({ t, last }: { t: any; last: boolean }) {
  const { data } = useChat();
  const r = t.reply || {};
  const acts: any[] = r.actions || [];
  const runnable = acts.filter((ac) => !("screen_only" in ac));
  const a = r.ask_id ? data.asks[r.ask_id] : null;
  const bd = r.build_discarded;
  const proposals = has(r.values) || has(r.answers) || has(r.records) || r.build || r.finish || runnable.length > 0;
  return (
    <>
      <div className="bubble bubble-bot" data-key={`turn-${t.id}-reply`}>
        <p className="prewrap">{r.reply}</p>
        {r.lookup && r.lookup.scanned ? (
          <p className="meta-text" data-lookup-note="">앱 기록 {groupInt(r.lookup.scanned)}건을 찾아봤어요{r.lookup.matched ? ` · 맞는 기록 ${groupInt(r.lookup.matched)}건${has(r.lookup.apps) ? ` (${r.lookup.apps.join(", ")})` : ""}` : ""}</p>
        ) : null}
        {r.open && <a className="btn" href={r.open.url}>{r.open.label} 열기</a>}
      </div>
      {a && <Ask t={t} a={a} />}
      {r.build_error && <div className="bubble bubble-error" role="alert" data-key={`turn-${t.id}-build-error`}>앱 설계도를 만들지 못했어요. {r.build_error}</div>}
      {r.finish_error && <div className="bubble bubble-error" role="alert" data-key={`turn-${t.id}-finish-error`}>{r.finish_error}</div>}
      {bd && <p className="note" data-key={`turn-${t.id}-discarded`}>{bd.icon} {bd.name} {bd.app_id ? "고치기" : "만들기"}를 취소했어요.</p>}
      {(r.action_errors || []).map((msg: string, i: number) => (
        <div key={i} className="bubble bubble-error" role="alert" data-key={`turn-${t.id}-action-error-${i}`}>부탁한 일 중에 여기서 할 수 없는 것이 있어요. {msg}</div>
      ))}
      {acts.map((ac, i) => ac.screen_only ? (
        <div key={i} className="card proposal" data-key={`turn-${t.id}-action-link-${i}`} data-action-link={ac.key}>
          <p><strong>{ac.label}</strong>{ac.text && ac.text !== ac.label && <><br />{ac.text}</>}</p>
          <p className="meta-text">이 일은 채팅으로 대신 할 수 없어요. 화면에서 직접 해 주세요.</p>
          <div className="actions"><a className="btn" href={ac.url}>화면에서 하기</a></div>
        </div>
      ) : null)}
      {r.build_questions && last && <ClarifyCard t={t} bq={r.build_questions} />}
      {r.build_plan && <PlanCard t={t} bp={r.build_plan} built={data.plans_built.includes(t.id)} />}
      {proposals && t.applied == null ? <ProposalCard t={t} r={r} acts={acts} /> : has(t.applied) ? <AppliedNotes t={t} acts={acts} /> : null}
    </>
  );
}

export function Turn({ t, last, live }: { t: any; last: boolean; live: any }) {
  const { say } = useChat();
  return (
    <Fragment>
      {has(t.attachments) && <Files t={t} />}
      {t.message && <div className="bubble bubble-me prewrap" data-key={`turn-${t.id}-me`}>{t.message}</div>}
      {t.status === "queued" || t.status === "running" ? (
        <Waiting t={t} live={live} />
      ) : t.status === "error" && t.stopped_at ? (
        <div className="bubble bubble-bot waiting-box is-stopped" id={`turn-${t.id}`} data-key={`turn-${t.id}`}>
          <p className="meta-text">멈췄어요.</p>
          {t.message && last && <button type="button" className="btn btn-sm" data-resend={t.message} onClick={() => say(t.message, true)}>다시 보내기</button>}
        </div>
      ) : t.status === "error" ? (
        <div className="bubble bubble-error" role="alert" data-key={`turn-${t.id}-error`}>{t.error || "답을 만들지 못했어요."}</div>
      ) : (
        <Reply t={t} last={last} />
      )}
    </Fragment>
  );
}
