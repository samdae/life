/* 먼저 말 거는 비서 in the chat: its messages and the member's answers to them (해 줘 / 열기, 좋아요,
   관심 없어요, 덜 자주, the three levels of its first message). docs/impl/43-assistant-suggest.md */
import { useState } from "react";
import { api, go, toast } from "../../../core/web/ui/life";
import { cx } from "../../../core/web/ui/page";
import { useChat } from "./context";

const LEVEL_DONE: Record<string, string> = {
  off: "알겠어요. 먼저 말 걸지 않을게요. 설정의 '비서'에서 다시 켤 수 있어요.",
};

function Item({ it }: { it: any }) {
  const { say } = useChat();
  const [reaction, setReaction] = useState<string | null>(it.reaction || null);
  async function react(kind: string, event?: any) {
    const outside = kind === "acted" && !it.say && /^https?:/.test(it.url || "");
    if (event) event.preventDefault();
    if (outside) window.open(it.url, "_blank", "noopener"); /* before the await: popup blockers */
    try {
      await api("POST", `/api/nudges/items/${encodeURIComponent(it.id)}/react`, { reaction: kind });
      if (kind === "acted") {
        if (it.say) say(it.say, true);
        else if (!outside && it.url) go(it.url);
      } else if (kind === "liked") {
        setReaction("liked");
        toast("좋아요. 이런 걸 더 찾아올게요.");
      } else {
        setReaction("dismissed");
      }
    } catch (e: any) {
      toast((e && e.message) || "보내지 못했어요.");
    }
  }
  const dismissed = reaction === "dismissed";
  return (
    <li className={cx("nudge-item", dismissed && "is-dismissed")} data-nudge-item={it.id}>
      <p className="nudge-title">{it.title}</p>
      <p className="nudge-body">{it.body}</p>
      {it.why && <p className="meta-text">{it.why}</p>}
      {dismissed ? (
        <p className="meta-text" data-nudge-note="">알겠어요. 한 달 동안 이런 건 가져오지 않을게요.</p>
      ) : (
        <div className="nudge-actions">
          {it.say ? (
            <button type="button" className="btn btn-sm btn-primary" data-nudge-react="acted" data-say-now={it.say}
              onClick={() => react("acted")}>해 줘</button>
          ) : it.url ? (
            <a className="btn btn-sm btn-primary" href={it.url} data-nudge-react="acted" onClick={(e) => react("acted", e)}>열기</a>
          ) : null}
          <button type="button" className="btn btn-sm" data-nudge-react="liked" aria-pressed={reaction === "liked" ? "true" : "false"}
            onClick={() => react("liked")}>좋아요</button>
          <button type="button" className="btn btn-sm btn-quiet" data-nudge-react="dismissed" onClick={() => react("dismissed")}>관심 없어요</button>
        </div>
      )}
    </li>
  );
}

function Intro({ n }: { n: any }) {
  const [done, setDone] = useState<string | null>(null);
  async function level(value: string) {
    try {
      await api("POST", "/api/prefs/nudge", { level: value, nudge_id: Number(n.id) });
      setDone(LEVEL_DONE[value] || "고마워요. 쓸모 있는 게 있을 때만 찾아올게요.");
    } catch (e: any) {
      toast((e && e.message) || "보내지 못했어요.");
    }
  }
  if (done) return <p className="meta-text">{done}</p>;
  return (
    <div className="nudge-actions" data-nudge-intro="">
      <button type="button" className="btn btn-sm btn-primary" data-nudge-level="normal" onClick={() => level("normal")}>좋아요</button>
      <button type="button" className="btn btn-sm" data-nudge-level="sometimes" onClick={() => level("sometimes")}>가끔만</button>
      <button type="button" className="btn btn-sm btn-quiet" data-nudge-level="off" onClick={() => level("off")}>안 받을래요</button>
    </div>
  );
}

export function NudgeBubble({ n }: { n: any }) {
  async function less() {
    try {
      const result = await api("POST", `/api/nudges/${encodeURIComponent(n.id)}/less`);
      toast(`알겠어요. 덜 자주 올게요 (일주일에 ${result.cap}번까지).`);
    } catch (e: any) {
      toast((e && e.message) || "보내지 못했어요.");
    }
  }
  return (
    <div className="bubble bubble-bot nudge" id={`nudge-${n.id}`} data-key={`nudge-${n.id}`} data-nudge={n.id}
      data-unseen={n.seen_at ? undefined : ""}>
      <p className="nudge-from"><span aria-hidden="true">✨</span> 비서가 먼저 찾아왔어요</p>
      <p className="prewrap">{n.intro}</p>
      {n.kind === "intro" ? (
        !n.answered_at ? <Intro n={n} /> : <p className="meta-text">답해 주셔서 고마워요. 설정의 ‘비서’에서 언제든 바꿀 수 있어요.</p>
      ) : (
        <>
          <ul className="nudge-items">
            {(n.items || []).map((it: any) => <Item key={it.id} it={it} />)}
          </ul>
          <p className="nudge-foot meta-text">
            <button type="button" className="link-btn" data-nudge-less="" onClick={less}>덜 자주</button> · <a href="/settings#assistant">비서 설정</a>
          </p>
        </>
      )}
    </div>
  );
}

/* The messages on screen count as seen (the notice on the home goes). Said from the page once it is
   shown: the server marks nothing when it draws the page (a page is also fetched ahead of a click and
   again under a change). Each is said once per showing. */
export function unseenIds(data: any, said: Set<number>): number[] {
  const all: any[] = [...(data.nudges_after || [])];
  for (const list of Object.values(data.nudges_before || {})) all.push(...(list as any[]));
  return all.filter((n) => !n.seen_at && !said.has(n.id)).map((n) => n.id);
}
