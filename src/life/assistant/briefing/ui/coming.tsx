/* 다가오는 일 (the home and the briefing): one row per thing on a date, with ✓ that hides it
   (coming.seen) and 되돌리기 in the toast. */
import { useLayoutEffect, useRef, useState } from "react";
import { dday, kdate } from "../../../core/web/ui/fmt";
import { api, refresh, toast } from "../../../core/web/ui/life";

const rowKey = (r: any) => `${r.key}@${r.date}`;

function fold(row: HTMLElement | null | undefined, open: boolean, done?: () => void) {
  if (!row || !row.animate || matchMedia("(prefers-reduced-motion: reduce)").matches) {
    if (done) done();
    return;
  }
  const frames = [{ height: `${row.scrollHeight}px`, opacity: 1 }, { height: "0px", opacity: 0 }];
  if (open) frames.reverse();
  row.animate(frames, { duration: 240, easing: "cubic-bezier(0.2, 0.8, 0.2, 1)" }).onfinish = done || null;
}

export function ComingRow({ r, onSeen, busy, rowRef }: { r: any; onSeen: () => void; busy: boolean; rowRef: (el: HTMLLIElement | null) => void }) {
  return (
    <li ref={rowRef} className="drow coming-row" data-coming={r.key} data-date={r.date}><a href={r.url}>
      {r.days < 0 ? <span className="dchip due-late">{-r.days}일 지남</span> : <span className={`dchip${r.days <= 3 ? " due-soon" : ""}`}>{dday(r.date)}</span>}
      <span className="drow-text"><span className="drow-main">{r.title}</span><span className="drow-sub">{r.icon} {r.source} · {kdate(r.date)}</span></span></a>
      <button type="button" className="icon-btn coming-ok" data-coming-seen="" aria-label={`${r.title} 확인했어요, 숨기기`} title="확인" disabled={busy} onClick={onSeen}>✓</button></li>
  );
}

/* The rows (the first `limit` of those not hidden). A hidden row folds away; 되돌리기 brings it back
   while the page still has it, else the page is drawn again. */
export function ComingList({ rows, limit }: { rows: any[]; limit?: number }) {
  const [hidden, setHidden] = useState<Set<string>>(() => new Set());
  const [busy, setBusy] = useState<string | null>(null);
  const els = useRef(new Map<string, HTMLLIElement>());
  const opening = useRef<string | null>(null);
  const rowsRef = useRef(rows);
  rowsRef.current = rows;

  useLayoutEffect(() => {
    if (!opening.current) return;
    fold(els.current.get(opening.current), true);
    opening.current = null;
  });

  async function seen(r: any) {
    const key = rowKey(r);
    const body = { key: r.key, date: r.date };
    setBusy(key);
    try {
      await api("POST", "/api/coming/seen", body);
    } catch (e: any) {
      toast((e && e.message) || "숨기지 못했어요.");
      return;
    } finally {
      setBusy(null);
    }
    fold(els.current.get(key), false, () => setHidden((old) => new Set(old).add(key)));
    toast("다가오는 일에서 숨겼어요.", {
      action: "되돌리기",
      onAction: async () => {
        try {
          await api("POST", "/api/coming/seen", { undo: true, ...body });
        } catch (e: any) {
          toast((e && e.message) || "되돌리지 못했어요.");
          return;
        }
        if (rowsRef.current.some((x) => rowKey(x) === key)) {
          opening.current = key; /* back where it was, while the page still has it */
          setHidden((old) => {
            const next = new Set(old);
            next.delete(key);
            return next;
          });
        } else {
          refresh();
        }
      },
    });
  }

  const shown = rows.filter((r) => !hidden.has(rowKey(r)));
  return (
    <ul className="rows">
      {(limit ? shown.slice(0, limit) : shown).map((r) => {
        const key = rowKey(r);
        return (
          <ComingRow key={key} r={r} busy={busy === key} onSeen={() => seen(r)}
            rowRef={(el) => { if (el) els.current.set(key, el); else els.current.delete(key); }} />
        );
      })}
    </ul>
  );
}
