/* Waiting for work the server does in the background (an answer, a run): while any of `waits` is
   queued or running, each is asked for every POLL_MS; when one is done (or failed) the page is drawn
   again in place (Life.refresh) and the redraw brings the result. A redraw asked for is waited for
   REDRAW_MS before asking again. `onRow` hears what a look learned (progress) without a redraw. */
import { useEffect, useRef } from "react";
import { api, refresh } from "./life";
import { usePage } from "./page";

const POLL_MS = 2000;
const REDRAW_MS = 10000;

export type Wait = { key: string; url: string };

export function useWaiting(waits: Wait[], onRow?: (wait: Wait, row: any) => void): () => void {
  const { data } = usePage();
  const state = useRef({ gone: false, askedAt: 0 });
  useEffect(() => () => { state.current.gone = true; }, []);
  useEffect(() => { state.current.askedAt = 0; }, [data]); /* the redraw came */

  function redraw() {
    if (state.current.gone) return;
    state.current.askedAt = Date.now();
    refresh();
  }

  const key = waits.map((w) => w.url).join(" ");
  useEffect(() => {
    if (!waits.length) return;
    const timer = setInterval(async () => {
      if (Date.now() - state.current.askedAt < REDRAW_MS) return; /* the page is being drawn again */
      for (const w of waits) {
        try {
          const row = await api("GET", w.url);
          if (state.current.gone) return;
          if (row.status === "done" || row.status === "error") {
            redraw();
            return;
          }
          if (onRow) onRow(w, row);
        } catch (e) {
          /* keep polling: a short network gap should not stop the page */
        }
      }
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps
  return redraw;
}
