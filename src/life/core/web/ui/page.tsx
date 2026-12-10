/* A React page in the shell. The server sends the page (base.html) with its data as JSON in
   <script type="application/json" data-page-data> and an empty <div data-react-root> inside <main>;
   definePage registers the page with the shell (Life.page): mount draws it, update draws it again
   with the data of a redraw in place (Life.refresh, a change on the server), unmount takes it off.
   Drawing is synchronous (flushSync), so the shell can place the page right after. */
import { createContext, useContext, useState, type ComponentType, type ReactNode } from "react";
import { flushSync } from "react-dom";
import { createRoot, type Root } from "react-dom/client";
import { setClock } from "./fmt";

export interface PageOptions {
  /* false: the page is not redrawn underneath when the server's data changes (it polls itself); a
     function is asked each time the data changes (not while something on the page holds its own state) */
  live?: boolean | (() => boolean);
  /* place the page's own scroll when it is drawn anew (the chat starts at its end): true when it did */
  start?: (root: HTMLElement) => boolean;
  /* after the page was drawn again in place (Life.refresh, a change on the server) */
  updated?: (root: HTMLElement) => void;
}

interface PageContext {
  data: any;
  root: HTMLElement;
}

const Page = createContext<PageContext | null>(null);

/* the page's data and its <main> */
export function usePage(): PageContext {
  const page = useContext(Page);
  if (!page) throw new Error("usePage outside a page");
  return page;
}

function readData(root: HTMLElement): any {
  const script = root.querySelector("script[data-page-data]");
  const envelope = script ? JSON.parse(script.textContent || "null") : null;
  if (envelope) setClock(envelope.today, envelope.tz);
  return envelope ? envelope.data : null;
}

export const drawn: { count: number } = { count: 0 };

export function definePage(name: string, Component: ComponentType<{ data: any }>, options: PageOptions = {}) {
  let reactRoot: Root | null = null;
  function draw(root: HTMLElement) {
    const data = readData(root);
    flushSync(() => {
      reactRoot!.render(
        <Page.Provider value={{ data, root }}>
          <Component data={data} />
        </Page.Provider>,
      );
    });
    drawn.count += 1;
  }
  const def: any = {
    mount(root: HTMLElement) {
      const container = root.querySelector("[data-react-root]");
      if (!container) return;
      reactRoot = createRoot(container);
      draw(root);
    },
    update(root: HTMLElement) {
      if (!reactRoot) return;
      draw(root);
      if (options.updated) options.updated(root);
    },
    unmount() {
      if (reactRoot) reactRoot.unmount();
      reactRoot = null;
    },
  };
  if (typeof options.live === "function") Object.defineProperty(def, "live", { get: options.live });
  else if (options.live !== undefined) def.live = options.live;
  if (options.start) def.start = options.start;
  window.Life.page(name, def);
}

/* ---- small parts every page uses ---- */

/* Jinja's truth: empty lists and objects are false too */
export function has(value: any): boolean {
  if (!value) return false;
  if (Array.isArray(value)) return value.length > 0;
  if (typeof value === "object") return Object.keys(value).length > 0;
  return true;
}

export function cx(...names: any[]): string {
  return names.filter(Boolean).join(" ");
}

/* The error line of a form or card: hidden while there is nothing to say. */
export function ErrorLine({ text, className = "error" }: { text?: string | null; className?: string }) {
  return (
    <p className={className} role="alert" data-error="" hidden={!text}>
      {text || ""}
    </p>
  );
}

/* What Life.busy did for a button: disabled and .is-busy while the work runs, another label if given.
   Resolves to what the work gave, or undefined when the button was busy already. */
export function useBusy(): [string | null, <T>(key: string, work: () => Promise<T>) => Promise<T | undefined>] {
  const [busy, setBusy] = useState<string | null>(null);
  async function run<T>(key: string, work: () => Promise<T>): Promise<T | undefined> {
    if (busy) return undefined;
    setBusy(key);
    try {
      return await work();
    } finally {
      setBusy(null);
    }
  }
  return [busy, run];
}

interface BusyButtonProps {
  busy: boolean;
  busyLabel?: string;
  className?: string;
  type?: "button" | "submit";
  disabled?: boolean;
  onClick?: (event: any) => void;
  children: ReactNode;
  [attr: string]: any;
}

export function BusyButton({ busy, busyLabel, className = "btn", type = "button", disabled, onClick, children, ...rest }: BusyButtonProps) {
  return (
    <button {...rest} type={type} className={cx(className, busy && "is-busy")} disabled={busy || disabled}
      aria-busy={busy ? "true" : undefined} onClick={onClick}>
      {busy && busyLabel ? busyLabel : children}
    </button>
  );
}

/* the message of an error from Life.api, or a general one */
export function messageOf(error: any, fallback = "처리하지 못했어요. 잠시 뒤에 다시 시도하세요."): string {
  return (error && error.message) || fallback;
}
