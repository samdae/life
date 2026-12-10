/* The page around an app frame: answers the frame's window.life calls (life/tools/appkit/frame_bridge.js).
   On an app page the answers come from life's database through the API; in a chat preview they come
   from memory (seeded with the proposed starter records, values checked by the server), so nothing is
   stored. Only messages from an attached frame's own window are answered. docs/impl/22-tools-appkit.md

   <AppFrame> and <PreviewFrame> attach their iframe while it is on the page; an AppFrame whose
   `version` changes (another screen behind the same address) loads again. The bridge has no message
   that tells a frame its records changed elsewhere: a screen reads them again on its next life.list. */
import { useEffect, useRef } from "react";
import { api, toast } from "../../../core/web/ui/life";

type Backend = Record<string, (args: any) => Promise<any>>;
interface Bridge {
  backend: Backend;
  onError?: (message: string) => void;
}

const OPS = ["list", "add", "update", "remove", "get", "set", "call", "jobs", "run_job"];
const bridges = new Map<HTMLIFrameElement, Bridge>();

function frameOf(source: MessageEventSource | null): HTMLIFrameElement | null {
  for (const frame of bridges.keys()) if (frame.contentWindow === source) return frame;
  return null;
}

async function onMessage(event: MessageEvent) {
  const m = event.data;
  if (!m || m.life !== 1 || !event.source) return;
  const frame = frameOf(event.source);
  if (!frame) return;
  const bridge = bridges.get(frame)!;
  const args = m.args || {};
  if (m.op === "hello") { /* the frame holds its calls until this answer (frame_bridge.js) */
    frame.contentWindow!.postMessage({ life: 1, op: "hello" }, "*");
    return;
  }
  if (m.op === "error") {
    bridge.onError?.(String(args.message || ""));
    return;
  }
  if (m.op === "toast") {
    toast(String(args.text || "").slice(0, 200));
    return;
  }
  const reply: any = { life: 1, id: m.id };
  try {
    if (OPS.indexOf(m.op) < 0) throw new Error("알 수 없는 요청이에요.");
    reply.data = await bridge.backend[m.op](args);
    reply.ok = true;
  } catch (err: any) {
    reply.ok = false;
    reply.error = (err && err.message) || "요청을 처리하지 못했어요.";
    toast(reply.error);
  }
  if (frame.contentWindow) frame.contentWindow.postMessage(reply, "*"); /* the frame may have left meanwhile */
}

function attach(frame: HTMLIFrameElement, bridge: Bridge): () => void {
  if (!bridges.size) window.addEventListener("message", onMessage);
  bridges.set(frame, bridge);
  return () => {
    bridges.delete(frame);
    if (!bridges.size) window.removeEventListener("message", onMessage);
  };
}

export function serverBackend(appId: number | string): Backend {
  const base = `/api/apps/${encodeURIComponent(appId)}`;
  const coll = (args: any) => encodeURIComponent(String(args.collection || ""));
  return {
    list: async (args) => (await api("GET", `${base}/records?collection=${coll(args)}`)).records,
    add: async (args) => (await api("POST", `${base}/records`, { collection: args.collection, values: args.values })).record,
    update: async (args) =>
      (await api("POST", `${base}/records/${encodeURIComponent(args.id)}`, { values: args.values, merge: true })).record,
    remove: async (args) => {
      await api("POST", `${base}/records/${encodeURIComponent(args.id)}/delete`);
      return true;
    },
    get: async (args) => (await api("GET", `${base}/single/${coll(args)}`)).values,
    set: async (args) => (await api("POST", `${base}/single/${coll(args)}`, { values: args.values })).record.values,
    call: async (args) =>
      (await api("POST", `${base}/call/${encodeURIComponent(String(args.name || ""))}`, { args: args.args || {} })).result,
    jobs: async () => (await api("GET", `${base}/jobs`)).jobs,
    run_job: async (args) => {
      const r = await api("POST", `${base}/jobs/${encodeURIComponent(String(args.key || ""))}/run`);
      if (!r.ok) throw new Error(r.error || "실행하지 못했어요.");
      return r.result;
    },
  };
}

const clone = (value: any) => JSON.parse(JSON.stringify(value));

export function memoryBackend(turnId: number | string, seed: any[], collections: string[]): Backend {
  const rows: any[] = [];
  const known = (collection: string) => {
    if (collections.indexOf(collection) < 0) throw new Error(`이 앱에는 '${collection}' 기록 묶음이 없어요.`);
  };
  let nextId = 1;
  const now = new Date().toISOString();
  for (const s of seed || []) rows.push({ id: nextId++, collection: s.collection, values: s.values, created_at: now, updated_at: now });
  const check = async (collection: string, values: any) =>
    (await api("POST", `/api/chat/${encodeURIComponent(turnId)}/check`, { collection, values: values || {} })).values;
  const find = (id: any) => {
    const row = rows.find((r) => r.id === Number(id));
    if (!row) throw new Error("그 기록을 찾을 수 없어요.");
    return row;
  };
  const single = (collection: string) => {
    for (let i = rows.length - 1; i >= 0; i--) if (rows[i].collection === collection) return rows[i];
    return null;
  };
  const merged = (old: any, changes: any) => {
    const out = clone(old || {});
    for (const k of Object.keys(changes || {})) {
      if (changes[k] === null) delete out[k];
      else out[k] = changes[k];
    }
    return out;
  };
  const testRun = async (name: string, args: any) => {
    const r = await api("POST", `/api/chat/${encodeURIComponent(turnId)}/call/${encodeURIComponent(name)}`, { args });
    toast("미리보기라 시험으로 돌렸어요.");
    return r.result;
  };
  return {
    list: async (args) => {
      known(args.collection);
      return clone(rows.filter((r) => r.collection === args.collection).reverse());
    },
    add: async (args) => {
      const values = await check(args.collection, args.values);
      const stamp = new Date().toISOString();
      const row = { id: nextId++, collection: args.collection, values, created_at: stamp, updated_at: stamp };
      rows.push(row);
      return clone(row);
    },
    update: async (args) => {
      const row = find(args.id);
      row.values = await check(row.collection, merged(row.values, args.values));
      row.updated_at = new Date().toISOString();
      return clone(row);
    },
    remove: async (args) => {
      rows.splice(rows.indexOf(find(args.id)), 1);
      return true;
    },
    get: async (args) => {
      known(args.collection);
      const row = single(args.collection);
      return row ? clone(row.values) : {};
    },
    set: async (args) => {
      const row = single(args.collection);
      const values = await check(args.collection, merged(row ? row.values : {}, args.values));
      if (row) row.values = values;
      else rows.push({ id: nextId++, collection: args.collection, values, created_at: now, updated_at: now });
      return clone(values);
    },
    /* the app's server code in a preview: a test run (records in memory on the server, no pushes) */
    call: (args) => testRun(String(args.name || ""), args.args || {}),
    jobs: async () => [],
    run_job: (args) => testRun(String(args.key || ""), {}),
  };
}

/* A chat preview of a proposed app: answered from memory, starting from its seed. */
export function PreviewFrame({ turnId, name, sandbox, seed, collections }:
  { turnId: number; name: string; sandbox: string; seed: any[]; collections: string[] }) {
  const ref = useRef<HTMLIFrameElement>(null);
  const errorRef = useRef<HTMLParagraphElement>(null);
  useEffect(() => attach(ref.current!, {
    backend: memoryBackend(turnId, seed, collections),
    onError: (message) => {
      const box = errorRef.current;
      if (!box) return;
      box.textContent = `미리보기에서 오류가 났어요: ${message}`;
      box.hidden = false;
    },
  }), [turnId]); // eslint-disable-line react-hooks/exhaustive-deps -- one memory per showing of the frame
  return (
    <div className="preview">
      <iframe ref={ref} className="preview-frame" src={`/chat/${turnId}/frame`} sandbox={sandbox}
        title={`${name} 미리보기`} data-preview-frame="" data-turn-id={turnId} data-collections={collections.join(",")} />
      <p className="meta-text">미리보기예요. 눌러 보고 넣어 봐도 저장되지 않아요.</p>
      <p className="error" role="alert" data-preview-error="" hidden ref={errorRef} />
    </div>
  );
}

/* An app's own screen, answered from the server. `onError`: what the screen reported going wrong.
   A new `version` (another screen behind the same address) loads the frame again. */
export function AppFrame({ appId, version, onError, ...attrs }:
  { appId: number; version: string; onError: (message: string) => void; [attr: string]: any }) {
  const ref = useRef<HTMLIFrameElement>(null);
  const onErrorRef = useRef(onError);
  onErrorRef.current = onError;
  useEffect(() => attach(ref.current!, { backend: serverBackend(appId), onError: (m) => onErrorRef.current(m) }), [appId]);
  const loaded = useRef(version);
  useEffect(() => {
    if (loaded.current === version) return;
    loaded.current = version;
    const frame = ref.current;
    if (frame) frame.src = frame.getAttribute("src") || ""; /* the same element, another screen behind its address */
  }, [version]);
  return <iframe ref={ref} data-app-frame="" data-app-id={appId} data-version={version} {...attrs} />;
}
