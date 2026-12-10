/* A bottom sheet (LifeUI.sheet) whose body React draws. `body(sheet)` is drawn into the sheet before it
   opens; what it puts in <sheet.Foot> goes to the sheet's foot (the row of buttons under the body).
   `focus`: a selector in the body that gets the focus when the sheet opens (else its first control).
   The sheet's React tree is taken away once the sheet has closed. */
import type { ReactNode } from "react";
import { createPortal, flushSync } from "react-dom";
import { createRoot } from "react-dom/client";
import { ui } from "./life";

export interface Sheet {
  close: (value?: any) => void;
  closed: Promise<any>;
  Foot: (props: { children: ReactNode }) => ReactNode;
}

export function openSheet(title: string, body: (sheet: Sheet) => ReactNode, opts: { focus?: string } = {}): Sheet {
  const host = document.createElement("div");
  const foot = document.createElement("div");
  foot.className = "lu-sheet-foot";
  let api: any = null;
  let resolveClosed: (value: any) => void = () => {};
  const sheet: Sheet = {
    close: (value) => api && api.close(value),
    closed: new Promise((resolve) => { resolveClosed = resolve; }),
    Foot: ({ children }) => createPortal(children, foot),
  };
  const root = createRoot(host);
  flushSync(() => root.render(<>{body(sheet)}</>));
  api = ui().sheet({ title, body: host, initialFocus: (opts.focus && host.querySelector(opts.focus)) || undefined });
  if (foot.childNodes.length) api.el.append(foot);
  api.closed.then((value: any) => {
    setTimeout(() => root.unmount());
    resolveClosed(value);
  });
  return sheet;
}
