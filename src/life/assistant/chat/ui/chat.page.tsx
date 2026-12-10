/* The chat page (/chat): the conversation with its cards and the assistant's own messages, and the
   composer. docs/impl/41-assistant-chat.md
   The page polls its own waiting turns (live: false) and is drawn again in place when one is answered
   (refreshAtEnd); what is typed and the picked files stay. Where it starts: start (below). */
import { useEffect, useMemo, useRef, useState } from "react";
import { api, refresh, ui } from "../../../core/web/ui/life";
import { BusyButton, definePage, ErrorLine, messageOf, usePage } from "../../../core/web/ui/page";
import { ChatContext, type Chat } from "./context";
import { NudgeBubble, unseenIds } from "./nudges";
import { Turn } from "./turn";

const MAX_FILES = 4;
const PHOTO_SIDE = 1600; /* longest side of a photo sent to the model */
const POLL_MS = 2000;
const REDRAW_MS = 10000; /* how long a redraw that was asked for is waited for before asking again */
const END = "#chat-end";
const SETTLE_MS = 2500; /* how long the page keeps its place while photos and previews still grow */
const SHORT_REPLY = 160; /* a reply this tall or less stays in view above the questions under it */
const MOVES = ["wheel", "touchstart", "keydown"]; /* the member moving the page first: the place is theirs */

/* ---- where the conversation is shown from ---- */

/* The questions of an app build that wait for answers start at the top, under the floating header
   (with the reply that asks them when it is short); anything else shows the end. */
function placeOnce(root: HTMLElement) {
  const all = root.querySelectorAll("[data-clarify]");
  const clarify = all.length ? (all[all.length - 1] as HTMLElement) : null;
  if (clarify) {
    const key = (clarify.getAttribute("data-key") || "").replace(/-clarify$/, "-reply");
    const reply = key ? (root.querySelector(`[data-key="${key}"]`) as HTMLElement | null) : null;
    (reply && reply.offsetHeight <= SHORT_REPLY ? reply : clarify).scrollIntoView({ block: "start" });
    return;
  }
  const end = root.querySelector(END);
  if (end) end.scrollIntoView({ block: "end" });
}

/* Photos, previews of apps and fonts still change the height for a moment: the place is kept until
   then, unless the member scrolls first. */
let settling: { stop: () => void } | null = null;
function place(root: HTMLElement) {
  placeOnce(root);
  if (settling) settling.stop();
  const chat = root.querySelector("#chat");
  if (!chat || !window.ResizeObserver) return;
  let done = false;
  const observer = new ResizeObserver(() => { if (!done) placeOnce(root); });
  const stop = () => {
    if (done) return;
    done = true;
    observer.disconnect();
    clearTimeout(timeout);
    MOVES.forEach((type) => root.removeEventListener(type, stop));
    settling = null;
  };
  const timeout = setTimeout(stop, SETTLE_MS);
  MOVES.forEach((type) => root.addEventListener(type, stop, { passive: true }));
  observer.observe(chat);
  settling = { stop };
}

/* a push or a notice opens the chat at one turn (an app build) or one of the assistant's messages */
function start(root: HTMLElement): boolean {
  const aimed = /^#(turn|nudge)-\d+$/.test(location.hash) ? root.querySelector(location.hash) : null;
  if (aimed) aimed.scrollIntoView({ block: "start" });
  else place(root);
  return true;
}

/* ---- sending ---- */

function sizeText(bytes: number): string {
  return bytes >= 1048576 ? (bytes / 1048576).toFixed(1) + "MB" : Math.max(1, Math.round(bytes / 1024)) + "KB";
}

/* A photo goes as a JPEG at most PHOTO_SIDE on its longest side: smaller to send and to read, and the
   re-drawing drops the location the phone stored in it. Kept as it is when the browser cannot draw it. */
async function shrink(file: File): Promise<File> {
  if (!/^image\//.test(file.type) || file.type === "image/gif" || !window.createImageBitmap) return file;
  let bitmap: ImageBitmap;
  try {
    bitmap = await createImageBitmap(file, { imageOrientation: "from-image" });
  } catch (e) {
    return file;
  }
  const scale = Math.min(1, PHOTO_SIDE / Math.max(bitmap.width, bitmap.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(bitmap.width * scale);
  canvas.height = Math.round(bitmap.height * scale);
  const ctx = canvas.getContext("2d")!;
  ctx.fillStyle = "#fff"; /* a transparent PNG becomes white, not black */
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  bitmap.close();
  const blob: Blob | null = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.85));
  if (!blob || (blob.size >= file.size && scale === 1 && file.type === "image/jpeg")) return file;
  return new File([blob], file.name.replace(/\.[^.]+$/, "") + ".jpg", { type: "image/jpeg" });
}

/* an answer still on its way: "now" (answered alongside it), "after", or null (closed) */
function chooseWhen(): Promise<string | null> {
  const body = document.createElement("div");
  for (const [title, text] of [["답 받고 보내기", "앞 답이 나온 뒤에 그 내용까지 보고 이어서 답해요."],
    ["지금 보내기", "앞 답을 기다리지 않고 바로 답해요. 앞 답 내용은 모르고 답해요."]]) {
    const p = document.createElement("p");
    const strong = document.createElement("strong");
    strong.textContent = title;
    p.append(strong, " " + text);
    body.appendChild(p);
  }
  return ui().sheet({
    title: "아직 앞 답을 만드는 중이에요",
    body,
    actions: [{ label: "지금 보내기", value: "now" }, { label: "답 받고 보내기", kind: "btn-primary", value: "after" }],
  }).closed;
}

function Composer({ text, setText, picked, setPicked, send, busy, error, setError }: any) {
  const fileRef = useRef<HTMLInputElement>(null);
  function pick(event: any) {
    setError("");
    const next = [...picked];
    for (const file of Array.from(event.target.files as FileList)) {
      if (next.length < MAX_FILES) next.push(file);
      else setError(`파일은 한 번에 ${MAX_FILES}개까지 올릴 수 있어요.`);
    }
    event.target.value = "";
    setPicked(next);
  }
  return (
    <form className="composer" data-chat-form="" onSubmit={(e) => { e.preventDefault(); send(); }}>
      <ul className="attach-list" data-attach-list="" hidden={!picked.length}>
        {picked.map((file: File, i: number) => (
          <li key={`${file.name}-${i}`}>
            <span className="attach-name">{(/^image\//.test(file.type) ? "🖼️ " : "📄 ") + file.name}</span>
            <span className="meta-text">{sizeText(file.size)}</span>
            <button type="button" aria-label={`${file.name} 빼기`} onClick={() => setPicked(picked.filter((_: File, k: number) => k !== i))}>✕</button>
          </li>
        ))}
      </ul>
      <input ref={fileRef} type="file" id="chat-files" className="sr-only" multiple data-attach-input="" tabIndex={-1}
        accept="image/*,.pdf,.hwp,.hwpx,.docx,.txt,.csv,.md,application/pdf,text/plain" onChange={pick} />
      <button type="button" className={`icon-btn quiet attach-btn${picked.length ? " is-on" : ""}`} data-attach-button=""
        aria-label="사진이나 파일 붙이기" onClick={() => fileRef.current && fileRef.current.click()}>
        <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M20.5 11.5l-8.2 8.2a5 5 0 0 1-7.1-7.1l8.6-8.6a3.4 3.4 0 0 1 4.8 4.8l-8.6 8.6a1.7 1.7 0 0 1-2.4-2.4l7.9-7.9" /></svg>
      </button>
      <label className="sr-only" htmlFor="chat-input">메시지</label>
      <textarea id="chat-input" rows={1} maxLength={2000} placeholder="편하게 말해 주세요" value={text}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
            e.preventDefault();
            send();
          }
        }} />
      <BusyButton type="submit" className="icon-btn" aria-label="보내기" busy={busy}>
        <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M12 19V5M6 11l6-6 6 6" /></svg>
      </BusyButton>
      <ErrorLine text={error} />
    </form>
  );
}

function ChatPage({ data }: { data: any }) {
  const { root } = usePage();
  const [text, setText] = useState<string>(data.say || "");
  const [picked, setPicked] = useState<File[]>([]);
  const [error, setError] = useState("");
  const [sending, setSending] = useState(false);
  const [live, setLive] = useState<Record<string, any>>({}); /* what the polling learned: progress, stage */
  const state = useRef({ text, picked, sending, gone: false, askedAt: 0 });
  state.current.text = text;
  state.current.picked = picked;
  state.current.sending = sending;

  useEffect(() => () => { state.current.gone = true; }, []);

  /* a redraw came: polling may ask for the next one */
  useEffect(() => { state.current.askedAt = 0; }, [data]);

  function refreshAtEnd() {
    if (state.current.gone) return;
    state.current.askedAt = Date.now();
    history.replaceState(history.state, "", location.pathname + END);
    refresh();
  }

  const waiting = data.turns.some((t: any) => t.status === "queued" || t.status === "running");

  async function send(given?: string) {
    if (state.current.sending) return;
    const words = (given !== undefined ? given : state.current.text).trim();
    const files = state.current.picked;
    setError("");
    if (!words && !files.length) {
      setError("하고 싶은 말을 적어 주세요.");
      return;
    }
    const when = waiting ? await chooseWhen() : "after";
    if (!when || state.current.gone) return;
    const now = when === "now";
    setSending(true);
    let sent = false;
    try {
      if (files.length) {
        const body = new FormData();
        body.append("message", words);
        if (now) body.append("now", "1");
        for (const one of files) {
          const file = await shrink(one);
          body.append("files", file, file.name);
        }
        await api("POST", "/api/chat/files", body);
      } else {
        await api("POST", "/api/chat", { message: words, now });
      }
      sent = true;
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setSending(false);
    }
    if (!sent) return;
    setText("");
    setPicked([]);
    refreshAtEnd();
  }

  const chat: Chat = {
    data,
    refreshAtEnd,
    say(words: string, now?: boolean) {
      setText(words);
      if (now) send(words);
      else (root.querySelector("#chat-input") as HTMLElement | null)?.focus();
    },
  };

  /* ---- wait for a reply, or for an ask's answer ---- */
  const waits = useMemo(() => {
    const list: { key: string; url: string }[] = [];
    for (const t of data.turns) {
      if (t.status === "queued" || t.status === "running") list.push({ key: String(t.id), url: `/api/chat/${encodeURIComponent(t.id)}` });
      const a = t.reply && t.reply.ask_id ? data.asks[t.reply.ask_id] : null;
      if (a && (a.status === "queued" || a.status === "running")) list.push({ key: `ask-${a.id}`, url: `/api/ask/${encodeURIComponent(a.id)}` });
    }
    return list;
  }, [data]);
  useEffect(() => {
    if (!waits.length) return;
    const timer = setInterval(async () => {
      if (Date.now() - state.current.askedAt < REDRAW_MS) return; /* the page is being drawn again */
      for (const w of waits) {
        try {
          const row = await api("GET", w.url);
          if (state.current.gone) return;
          if (row.status === "done" || row.status === "error") {
            refreshAtEnd(); /* the page drawn again has the answer in the waiting box's place */
            return;
          }
          if (row.progress || row.stage) setLive((old) => ({ ...old, [w.key]: { progress: row.progress, stage: row.stage } }));
        } catch (e) {
          /* keep polling: a short network gap should not stop the page */
        }
      }
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [waits]); // eslint-disable-line react-hooks/exhaustive-deps

  /* ---- the assistant's messages on screen count as seen ---- */
  const said = useRef(new Set<number>());
  useEffect(() => {
    const ids = unseenIds(data, said.current);
    if (!ids.length) return;
    ids.forEach((id) => said.current.add(id));
    api("POST", "/api/nudges/seen", { ids }).catch(() => {});
  }, [data]);

  const counts = data.counts;
  const turns: any[] = data.turns;
  return (
    <ChatContext.Provider value={chat}>
      <h1 className="sr-only">채팅</h1>
      <header className="chat-top">
        <a className="glass-pill" href="/briefing"><span className="logo-dot" aria-hidden="true">L</span><span className="pill-text">오늘 · 할 일 {counts.todo} · 혜택 {counts.benefits}</span></a>
        <span className="spacer" />
        <a className="glass-btn" href="/apps" aria-label="홈">
          <svg viewBox="0 0 24 24" width="21" height="21" fill="none" stroke="currentColor" strokeWidth="1.9" aria-hidden="true"><rect x="4" y="4" width="6.5" height="6.5" rx="2" /><rect x="13.5" y="4" width="6.5" height="6.5" rx="2" /><rect x="4" y="13.5" width="6.5" height="6.5" rx="2" /><rect x="13.5" y="13.5" width="6.5" height="6.5" rx="2" /></svg>
        </a>
        <a className="glass-btn" href="/settings" aria-label="설정">
          <svg viewBox="0 0 24 24" width="21" height="21" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" aria-hidden="true"><path d="M4 7h9M17 7h3M4 17h3M11 17h9" /><circle cx="15" cy="7" r="2" /><circle cx="9" cy="17" r="2" /></svg>
        </a>
      </header>
      {data.open_questions ? (
        <a className="notice notice-link" href="/questions" data-key="open-questions">답을 기다리는 질문이 {data.open_questions}건 있어요. 여기 채팅으로 답해도 돼요.</a>
      ) : null}
      <div className="chat" id="chat">
        {!turns.length && !data.nudges_after.length && (
          <div className="bubble bubble-bot" data-key="hello">
            <p>안녕하세요. 편하게 말해 주세요.</p>
            {data.profile_empty && <p>먼저 내 상황(나이, 사는 곳, 가족, 하는 일, 집)을 말해 주면 받을 수 있는 혜택을 찾는 데 써요.</p>}
            <p>혜택이나 세금을 물어봐도 되고, 가계부 같은 작은 앱을 만들어 달라고 해도 돼요.</p>
            <div className="examples">
              {[["저는 서른다섯이고 고양시에 전세로 살아요. 아내가 임신 중이에요", "내 상황 말하기"],
                ["임산부도 기차 할인 받을 수 있어?", "혜택 물어보기"],
                ["가계부 앱 만들어줘. 병원비는 따로 볼 수 있게", "앱 만들기"]].map(([words, label]) => (
                <button key={label} type="button" className="btn" data-say={words} onClick={() => chat.say(words)}>{label}</button>
              ))}
            </div>
          </div>
        )}
        {turns.map((t, i) => (
          <TurnWithNudges key={t.id} t={t} last={i === turns.length - 1} live={live[String(t.id)]} before={data.nudges_before[t.id] || []} />
        ))}
        {data.nudges_after.map((n: any) => <NudgeBubble key={`n${n.id}`} n={n} />)}
        <span id="chat-end" data-key="chat-end" />
      </div>
      <Composer text={text} setText={setText} picked={picked} setPicked={setPicked} send={() => send()} busy={sending}
        error={error} setError={setError} />
    </ChatContext.Provider>
  );
}

function TurnWithNudges({ t, last, live, before }: { t: any; last: boolean; live: any; before: any[] }) {
  return (
    <>
      {before.map((n) => <NudgeBubble key={`n${n.id}`} n={n} />)}
      <Turn t={t} last={last} live={live} />
    </>
  );
}

definePage("chat", ChatPage, {
  live: false,
  start,
  updated(root) {
    if (location.hash === END) place(root);
  },
});
