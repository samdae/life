/* The master's home (/apps, or /): what is coming, a widget per built-in app that has a headline number
   (its report's first tile), then every app at the same level — the built-in ones first, then the
   apps the owner made — and the projects that ended. Everything about an app comes from its report.
   docs/impl/40-assistant-briefing.md
   The app grid: press and hold an app and the apps wiggle; drag one and the others slide out of its
   way; 완료, a tap outside or Esc stops. The order is saved per member (the action prefs.app_order).
   Keyboard: in that mode the arrow keys move the focused app. */
import { useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { ProfileGate } from "../../../core/profile/ui/gate";
import { kdate, kdatetime, todayIso, weekday } from "../../../core/web/ui/fmt";
import { act, toast } from "../../../core/web/ui/life";
import { definePage } from "../../../core/web/ui/page";
import { ComingList } from "./coming";
import { Banners, NudgeNotice, ReportWidget } from "./report";

const HOLD_MS = 450;
const NEW_APP = `/chat?say=${encodeURIComponent("앱 만들어줘: ")}`;

function Ring({ ring }: { ring: any }) {
  const pct = Math.round((100 * ring.progress.done) / ring.progress.total);
  return (
    <a className={`widget accent-${ring.app.color}`} href={ring.app.url}>
      <span className="ring">
        <svg viewBox="0 0 56 56" width="56" height="56" aria-hidden="true">
          <circle className="ring-track" cx="28" cy="28" r="23" fill="none" strokeWidth="7" />
          <circle className="ring-fill" cx="28" cy="28" r="23" fill="none" strokeWidth="7" strokeLinecap={pct ? "round" : undefined}
            strokeDasharray={`${Math.round(pct * 1.445 * 10) / 10} 144.5`} transform="rotate(-90 28 28)" />
        </svg>
        <span className="ring-pct">{pct}%</span>
      </span>
      <span>
        <span className="widget-label">{ring.app.name}</span>
        <span className="widget-sub">{ring.progress.done} / {ring.progress.total} 완료</span>
      </span>
    </a>
  );
}

function AppGrid({ items, past }: { items: any[]; past: boolean }) {
  const given = items.map((it) => it.key).join(",");
  const [order, setOrder] = useState<string[]>(() => items.map((it) => it.key));
  const [editing, setEditing] = useState(false);
  const [delays, setDelays] = useState<Record<string, string>>({});
  const grid = useRef<HTMLElement>(null);
  const bar = useRef<HTMLDivElement>(null);
  const els = useRef(new Map<string, HTMLAnchorElement>());
  const st = useRef<any>({ editing: false, press: null, drag: null, saved: given, order });
  st.current.order = order;

  /* the server's order, while the member is not moving apps */
  useEffect(() => {
    if (st.current.editing || st.current.press) return;
    setOrder(given.split(",").filter(Boolean));
    st.current.saved = given;
  }, [given]);

  const byKey: Record<string, any> = Object.fromEntries(items.map((it) => [it.key, it]));
  const shown = [...order.filter((k) => byKey[k]), ...items.map((it) => it.key).filter((k) => !order.includes(k))];

  useEffect(() => {
    const s = st.current;
    const g = grid.current!;
    const keys = (): string[] => s.order;
    const iconOf = (target: any): HTMLAnchorElement | null => (target && target.closest ? target.closest("[data-app-key]") : null);

    async function save() {
      const now = keys().join(",");
      if (now === s.saved) return;
      try {
        await act("prefs.app_order", { order: keys() });
        s.saved = now;
      } catch (e) {
        toast("앱 순서를 저장하지 못했어요.");
      }
    }
    function enter() {
      if (s.editing) return;
      s.editing = true;
      setDelays(Object.fromEntries(keys().map((k) => [k, `${(-Math.random() * 0.26).toFixed(2)}s`])));
      setEditing(true);
      if (navigator.vibrate) navigator.vibrate(12);
    }
    function leave() {
      if (!s.editing) return;
      s.editing = false;
      setEditing(false);
      setDelays({});
      save();
    }
    s.leave = leave;

    /* moves an app in the order; the others slide from where they were (FLIP on `translate`, which
       leaves the wiggle on `transform` alone) */
    function move(key: string, to: number) {
      const list = keys();
      const others = list.filter((k) => k !== key);
      const before = new Map(others.map((k) => [k, els.current.get(k)!.getBoundingClientRect()]));
      const next = others.slice();
      next.splice(to, 0, key);
      flushSync(() => setOrder(next));
      s.order = next;
      others.forEach((k) => {
        const a = els.current.get(k)!;
        a.style.transition = "none";
        a.style.translate = "0px 0px";
        const after = a.getBoundingClientRect();
        const was = before.get(k)!;
        const dx = was.left - after.left;
        const dy = was.top - after.top;
        if (!dx && !dy) return;
        a.style.translate = `${dx}px ${dy}px`;
        void a.offsetWidth;
        a.style.transition = "translate 0.28s cubic-bezier(0.2, 0.8, 0.2, 1)";
        a.style.translate = "0px 0px";
      });
    }
    function follow(x: number, y: number) {
      const icon = s.drag.icon as HTMLAnchorElement;
      const box = g.getBoundingClientRect();
      icon.style.translate = `${x - s.drag.grabX - box.left - icon.offsetLeft}px ${y - s.drag.grabY - box.top - icon.offsetTop}px`;
    }
    function over(x: number, y: number): string | null {
      const box = g.getBoundingClientRect();
      for (const k of keys()) {
        const a = els.current.get(k)!;
        if (a === s.drag.icon) continue;
        const left = box.left + a.offsetLeft;
        const top = box.top + a.offsetTop;
        if (x >= left && x <= left + a.offsetWidth && y >= top && y <= top + a.offsetHeight) return k;
      }
      return null;
    }
    function startDrag(x: number, y: number) {
      const icon = s.press.icon as HTMLAnchorElement;
      const box = g.getBoundingClientRect();
      s.drag = { icon, key: icon.dataset.appKey, grabX: s.press.x - (box.left + icon.offsetLeft), grabY: s.press.y - (box.top + icon.offsetTop) };
      icon.classList.remove("is-dropping");
      icon.style.transition = "none";
      icon.classList.add("is-dragging");
      follow(x, y);
    }
    function endDrag() {
      if (!s.drag) return;
      const icon = s.drag.icon as HTMLAnchorElement;
      s.drag = null;
      icon.classList.add("is-dropping");
      icon.style.transition = "";
      icon.style.translate = "0px 0px";
      icon.classList.remove("is-dragging");
      setTimeout(() => { icon.classList.remove("is-dropping"); icon.style.translate = ""; }, 260);
      save();
    }

    function down(e: PointerEvent) {
      const icon = iconOf(e.target);
      if (!icon || (e.pointerType === "mouse" && e.button !== 0)) return;
      s.press = { icon, x: e.clientX, y: e.clientY, timer: null };
      if (!s.editing) {
        s.press.timer = setTimeout(() => { if (s.press) { s.press.held = true; enter(); } }, HOLD_MS);
      }
    }
    function moved(e: PointerEvent) {
      if (!s.press) return;
      const dist = Math.hypot(e.clientX - s.press.x, e.clientY - s.press.y);
      if (!s.editing) {
        if (dist > 8) { clearTimeout(s.press.timer); s.press = null; } /* a scroll, not a hold */
        return;
      }
      if (!s.drag && dist > 4) startDrag(e.clientX, e.clientY);
      if (!s.drag) return;
      e.preventDefault();
      follow(e.clientX, e.clientY);
      const target = over(e.clientX, e.clientY);
      if (target) {
        const others = keys().filter((k) => k !== s.drag.key);
        const after = keys().indexOf(s.drag.key) < keys().indexOf(target);
        move(s.drag.key, others.indexOf(target) + (after ? 1 : 0));
        follow(e.clientX, e.clientY);
      }
    }
    /* once the apps wiggle, a finger drag moves the app instead of scrolling the page */
    function touch(e: TouchEvent) { if (s.editing && s.press) e.preventDefault(); }
    function release() {
      if (!s.press) return;
      clearTimeout(s.press.timer);
      s.press = null;
      endDrag();
    }
    /* while wiggling, a tap does not open the app; a tap elsewhere stops. A hold that began the
       wiggle ends with a click on the app under the finger: that one is swallowed too. */
    function gridClick(e: MouseEvent) {
      if (!s.editing) return;
      e.preventDefault();
      if (!iconOf(e.target)) leave();
    }
    function menu(e: MouseEvent) { if (iconOf(e.target)) e.preventDefault(); }
    function outside(e: MouseEvent) {
      if (s.editing && !g.contains(e.target as Node) && !(bar.current && bar.current.contains(e.target as Node))) leave();
    }
    function key(e: KeyboardEvent) {
      if (!s.editing) return;
      if (e.key === "Escape") { leave(); return; }
      const icon = iconOf(document.activeElement);
      if (!icon || (e.key !== "ArrowLeft" && e.key !== "ArrowRight")) return;
      e.preventDefault();
      const list = keys();
      const k = icon.dataset.appKey!;
      const i = list.indexOf(k) + (e.key === "ArrowRight" ? 1 : -1);
      if (i < 0 || i >= list.length) return;
      move(k, i);
      els.current.get(k)!.focus();
      save();
    }

    const undo: (() => void)[] = [];
    const on = (target: any, type: string, fn: any, options?: any) => {
      target.addEventListener(type, fn, options);
      undo.push(() => target.removeEventListener(type, fn, options));
    };
    on(g, "pointerdown", down);
    on(window, "pointermove", moved, { passive: false });
    on(document, "touchmove", touch, { passive: false });
    on(window, "pointerup", release);
    on(window, "pointercancel", release);
    on(g, "click", gridClick, true);
    on(g, "contextmenu", menu);
    on(document, "click", outside);
    on(document, "keydown", key);
    return () => {
      if (s.press) clearTimeout(s.press.timer);
      undo.forEach((off) => off());
    };
  }, []);

  return (
    <>
      <nav ref={grid} className={`app-grid${editing ? " is-editing" : ""}`} aria-label="앱" data-app-grid="">
        {shown.map((k) => {
          const it = byKey[k];
          return (
            <a key={k} ref={(el) => { if (el) els.current.set(k, el); else els.current.delete(k); }}
              className={`app-icon accent-${it.color}`} href={it.url} data-app-key={k}
              style={delays[k] ? { animationDelay: delays[k] } : undefined}>
              <span className="app-glyph" aria-hidden="true">{it.icon}</span><span className="app-name">{it.name}</span>
              {it.badge ? <span className="app-badge" aria-label={it.badge_label}>{it.badge}</span> : null}
            </a>
          );
        })}
        {past && <a className="app-icon accent-gray" href="#past"><span className="app-glyph" aria-hidden="true">🗂️</span><span className="app-name">지난 앱</span></a>}
        <a className="app-icon app-new" href={NEW_APP}><span className="app-glyph" aria-hidden="true">＋</span><span className="app-name">새 앱 만들기</span></a>
      </nav>
      <div ref={bar} className="grid-edit-bar" data-grid-done="" hidden={!editing}>
        <span className="meta-text">끌어서 자리를 옮겨요</span>
        <button type="button" className="btn btn-primary btn-sm" data-grid-finish="" onClick={() => st.current.leave && st.current.leave()}>완료</button>
      </div>
    </>
  );
}

function Home({ data }: { data: any }) {
  const heads: any[] = data.heads;
  const coming: any[] = data.coming;
  const past: any[] = data.past;
  return (
    <>
      <header className="page-head">
        <p className="eyebrow">{kdate(todayIso())} {weekday()}요일</p>
        <h1 className="home-title">{data.busy ? `할 일 ${data.counts.todo}개${heads.map((h) => `, ${h.tile.label} ${h.tile.value}개`).join("")}` : "오늘은 챙길 게 없어요"}</h1>
      </header>
      <NudgeNotice nudge={data.nudge} />
      <ProfileGate empty={data.profile_empty} share={data.share} />
      <Banners banners={data.banners} />
      <section className="card" id="today" aria-labelledby="h-today">
        <div className="card-head">
          <h2 id="h-today">다가오는 일</h2>
          <a className="meta-text" href="/briefing">브리핑 열기</a>
        </div>
        {coming.length ? (
          <>
            <ComingList rows={coming} limit={3} />
            {coming.length > 3 && <a className="card-link" href="/briefing#today">{coming.length - 3}건 더 <span aria-hidden="true">›</span></a>}
          </>
        ) : <p className="card-why">가까운 날짜에 할 일이 없어요.</p>}
      </section>
      <div className="widgets">
        {heads.map((h) => <ReportWidget key={h.app.key} app={h.app} t={h.tile} />)}
        {data.ring ? <Ring ring={data.ring} /> : (
          <a className="widget" href={NEW_APP}>
            <span className="widget-icon" aria-hidden="true">＋</span>
            <span>
              <span className="widget-label">새 앱 만들기</span>
              <span className="widget-sub">채팅에서 "결혼 준비 앱 만들어줘"처럼 말해요</span>
            </span>
          </a>
        )}
      </div>
      <AppGrid items={data.grid} past={past.length > 0} />
      {!data.made.length && <p className="note">채팅에서 "육아일기 앱 만들어줘"처럼 말하면 여기에 생겨요. 모든 앱의 기록은 life 안에 함께 쌓여서 채팅에서 물어보거나 채팅으로 넣고 고칠 수 있어요.</p>}
      {past.length > 0 && (
        <section className="card" id="past" aria-labelledby="h-past">
          <h2 id="h-past">지난 프로젝트 <span className="count">{past.length}</span></h2>
          <ul className="list">
            {past.map((a) => (
              <li key={a.id} className="list-row"><a href={`/apps/${a.id}`}>
                <span className="list-main">{a.icon || "📋"} {a.name}</span>
                <span className="list-sub">{a.finished_at ? `${kdatetime(a.finished_at)} 마무리${a.summary_title ? ` · ${a.summary_title}` : ""}` : "보관함"}</span></a></li>
            ))}
          </ul>
          <p className="hint">끝난 프로젝트도 채팅에서 "결혼식 때 얼마 들었지?"처럼 물어볼 수 있어요.</p>
        </section>
      )}
    </>
  );
}

definePage("home", Home);
