/* The React side of boot.py: every domain's pages (ui/*.page.tsx), each registering itself with the
   shell (definePage) when it is loaded. This is the only file that knows them all. */
import { drawn } from "./core/web/ui/page";

const pages = import.meta.glob(["./**/ui/*.page.tsx", "./**/ui/*.frame.tsx", "./**/ui/*.section.tsx"], { eager: true });

(window as any).LifeReact = { pages: Object.keys(pages).length, drawn };
