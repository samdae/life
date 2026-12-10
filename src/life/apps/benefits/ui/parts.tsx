/* 정부 혜택's pieces: verdict and due badges, a briefing entry as a card, the pending banner, and
   marking an item (했어요, 받는 중, 관심 없음, 나중에, 되돌리기: benefit.state). */
import { useEffect, useState, type ReactNode } from "react";
import { Badge } from "../../../core/web/ui/badge";
import { dday, ddayClass, kdate } from "../../../core/web/ui/fmt";
import { api, refresh } from "../../../core/web/ui/life";
import { BusyButton, ErrorLine, has, messageOf, useBusy } from "../../../core/web/ui/page";

export function VerdictBadge({ verdict }: { verdict: any }) {
  if (verdict === "해당") return <Badge text="해당" kind="ok" />;
  if (verdict === "불확실") return <Badge text="불확실" kind="warn" />;
  if (verdict === "정보부족") return <Badge text="정보 부족" kind="warn" />;
  if (verdict === "비해당") return <Badge text="해당 안 됨" kind="gray" />;
  return verdict ? <Badge text={verdict} kind="gray" /> : null;
}

export function DueBadge({ due }: { due: any }) {
  if (!due) return null;
  return <span className={`due ${ddayClass(due)}`}>{kdate(due)} 까지 <strong>{dday(due)}</strong></span>;
}

/* Judging runs only in the dawn daily run (12-09): a run by hand held the one model call slot for half
   an hour and the chat waited behind it. */
export function PendingBanner({ count }: { count: number }) {
  if (!(count > 0)) return null;
  return (
    <div className="banner" data-pending-banner="">
      <p>아직 판정하지 않은 항목이 {count}건 있어요. 평일 새벽 매일 실행 때 판정해요.</p>
    </div>
  );
}

export function Chips({ list }: { list: any }) {
  if (!has(list)) return null;
  return <span className="tags">{list.map((c: string, i: number) => <span key={i} className="tag">{c}</span>)}</span>;
}

/* a 해야 할 일 list: each step, its due, whether the quote was found, what to bring */
export function Todo({ rows, dueText = false }: { rows: any[]; dueText?: boolean }) {
  return (
    <ul className="todo">
      {rows.map((t, i) => (
        <li key={i}>{t.text}
          {t.due ? <> <span className={`due ${ddayClass(t.due)}`}>{kdate(t.due)} {dday(t.due)}</span></>
            : dueText && t.due_text ? <> <span className="due">{t.due_text}</span></> : null}
          {(t.unverified || t.quote_verified === false) && <> <Badge text="원문 확인 필요" kind="danger" /></>}
          {has(t.documents) && <> <span className="todo-docs">준비물: {t.documents.join(", ")}</span></>}
        </li>
      ))}
    </ul>
  );
}

/* ---- marking ---- */

const STATE_NOTES: Record<string, string> = {
  done: "처리했다고 표시했어요.",
  yearly: "올해 한 것으로 표시했어요. 내년 이맘때 다시 보여드려요.",
  using: "내 혜택으로 옮겼어요. 앱 서랍의 '내 혜택'에서 볼 수 있어요.",
  ended: "끝난 것으로 표시했어요.",
  ignored: "관심 없음으로 표시했어요. 이 항목은 브리핑에서 빠져요.",
  later: "7일 뒤에 다시 보여드려요.",
};

/* A card of a list shows what was done once it is marked (the server has taken the item off the list),
   so while one does, the page does not follow the data (definePage's live). */
const handled = new Set<string>();
export const liveUnlessMarked = () => handled.size === 0;

export interface Mark {
  state: string | null;      /* null: 표시 지우기 / 되돌리기 */
  again?: number;            /* 올해 함: back after this many days */
  until?: string | null;     /* 기간 저장 */
  note?: string | null;      /* the words to show once done */
  noteKey?: string;
}

/* What the first button says and does (arrange.use_action on the server). */
export function useMark(a: any, consts: any): Mark {
  return { state: a.state, again: a.again ? consts.again_days : undefined, note: a.note, noteKey: a.again ? "yearly" : undefined };
}

/* Marking one item. `entry`: a card of a list, which shows the note and 되돌리기 once marked; else (the
   item page) the page is asked for again, which says what the server says. */
export function useMarking(itemId: any, entry: boolean) {
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [busy, run] = useBusy();
  const key = String(itemId);
  useEffect(() => () => { handled.delete(key); }, [key]);
  async function mark(m: Mark, button: string) {
    const body: any = { state: m.state };
    if (m.state === "later") body.snooze_days = 7;
    if (m.again) body.again_days = m.again;
    if (m.until !== undefined) body.until = m.until || null;
    setError("");
    let ok = false;
    await run(button, async () => {
      try {
        await api("POST", `/api/items/${encodeURIComponent(itemId)}/state`, body);
        ok = true;
      } catch (e) {
        setError(messageOf(e));
      }
    });
    if (!ok) return;
    if (entry && m.state !== null) {
      setNote(m.note || STATE_NOTES[m.noteKey || m.state] || "처리했어요.");
      handled.add(key);
      return;
    }
    setNote(null);
    handled.delete(key);
    refresh(); /* once the button is itself again: the page then says what the server says */
  }
  return { note, error, busy, mark };
}

/* A marked card: what was done, and 되돌리기. */
export function Handled({ marking, className, attrs }: { marking: ReturnType<typeof useMarking>; className: string; attrs: any }) {
  return (
    <article className={className} {...attrs} data-handled="">
      <p className="card-why">{marking.note}</p>
      <BusyButton className="btn btn-quiet" data-set-state="clear" busy={marking.busy === "clear"} onClick={() => marking.mark({ state: null }, "clear")}>되돌리기</BusyButton>
      <ErrorLine text={marking.error} />
    </article>
  );
}

/* A briefing entry as a card: what it is, why it applies, what to do, and the buttons. */
export function EntryCard({ e, consts, level = 3, actions = true }: { e: any; consts: any; level?: number; actions?: boolean }) {
  const marking = useMarking(e.item_id, true);
  const className = `card${e.grade === 1 ? " card-top" : ""}`;
  const attrs = { "data-entry": "", "data-item-id": e.item_id, "data-key": e.item_id ? `benefit-${e.item_id}` : undefined };
  if (marking.note !== null) return <Handled marking={marking} className={className} attrs={attrs} />;
  const H = `h${level}` as any;
  const title: ReactNode = e.headline || e.title;
  const a = e.use_action;
  const tags = e.tags || {};
  return (
    <article className={className} {...attrs}>
      {e.headline && e.title && e.headline !== e.title && <p className="eyebrow">{e.title}</p>}
      <H className="card-title">{e.item_id ? <a href={`/items/${e.item_id}`}>{title}</a> : title}</H>
      <Chips list={e.chips} />
      {e.why && <p className="card-why">{e.why}</p>}
      {(tags.pattern === "repeat" || tags.pattern === "ongoing") && tags.how && <p className="card-use"><strong>쓸 때</strong> {tags.how}</p>}
      {e.change_summary && <p className="card-change"><strong>바뀐 내용</strong> {e.change_summary}</p>}
      {has(e.todo) && <Todo rows={e.todo} />}
      <div className="meta">
        <DueBadge due={e.due} />
        {e.fresh ? <Badge text="새로" kind="blue" /> : e.changed ? <Badge text="바뀜" kind="blue" /> : null}
        {e.verdict === "불확실" && <Badge text="불확실" kind="warn" />}
        {e.confirmed === false && <Badge text="미확정" kind="blue" />}
        {e.unverified && <Badge text="원문 확인 필요" kind="danger" />}
        {e.basis_note && <Badge text="전년도 자료" kind="purple" />}
        {e.stale && <Badge text="재판정 대기" kind="gray" />}
        {consts.use_badges[tags.pattern] && <Badge text={consts.use_badges[tags.pattern]} kind="green" />}
        {(e.others || []).map((o: any, i: number) => <Badge key={i} text={o.label} kind="ok" />)}
      </div>
      {actions && e.item_id && (
        <>
          <div className="actions" data-actions="">
            <UseButton a={a} consts={consts} marking={marking} />
            <BusyButton className="btn" data-set-state="ignored" busy={marking.busy === "ignored"} onClick={() => marking.mark({ state: "ignored" }, "ignored")}>관심 없음</BusyButton>
            <BusyButton className="btn" data-set-state="later" busy={marking.busy === "later"} onClick={() => marking.mark({ state: "later" }, "later")}>나중에</BusyButton>
          </div>
          <ErrorLine text={marking.error} />
        </>
      )}
    </article>
  );
}

/* The first button: what the item is decides the word (신청함, 했어요, 확인함), how it is used decides the
   state (arrange.use_action). */
export function UseButton({ a, consts, marking }: { a: any; consts: any; marking: ReturnType<typeof useMarking> }) {
  return (
    <BusyButton className="btn btn-primary" data-set-state={a.state} data-again-days={a.again ? consts.again_days : undefined}
      data-done-note={a.note || undefined} busy={marking.busy === "use"} onClick={() => marking.mark(useMark(a, consts), "use")}>{a.label}</BusyButton>
  );
}

/* The badges of a benefit in use (내 혜택). */
export function InUseBadges({ c }: { c: any }) {
  return (
    <>
      {c.ended ? <Badge text="기간 끝남" kind="danger" /> : c.ending ? <Badge text="곧 끝나요" kind="warn" /> : null}
      {c.not_applicable && <Badge text="이제 해당 안 됨" kind="gray" />}
      {c.item_ended && <Badge text="끝난 제도" kind="gray" />}
    </>
  );
}
