/* The React side of boot.py: every domain's pages (ui/*.page.tsx), each registering itself with the
   shell (definePage) when it is loaded. This is the only file that knows them all.
   The parts pages are made of (frames, sections) are loaded first: the shell draws a page as soon as it
   is registered, and a part not loaded by then would be missing from it. */
import { drawn } from "./core/web/ui/page";

const parts = import.meta.glob(["./**/ui/*.frame.tsx", "./**/ui/*.section.tsx"], { eager: true });
const pages = import.meta.glob("./**/ui/*.page.tsx", { eager: true });

(window as any).LifeReact = { pages: Object.keys(pages).length, parts: Object.keys(parts).length, drawn };
