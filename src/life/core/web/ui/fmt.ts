/* What the templates' filters did (life.core.web.fmt), for the React pages: Korean dates, D-day
   labels, safe links, token counts. "Today" and the time zone are the server's, from the page. */
import { createElement, Fragment, type ReactNode } from "react";

let today = "";
let zone = "Asia/Seoul";

export function setClock(day: string, tz: string) {
  if (day) today = day;
  if (tz) zone = tz;
}

export function todayIso(): string {
  if (today) return today;
  return new Intl.DateTimeFormat("en-CA", { timeZone: zone }).format(new Date());
}

/* 'YYYY-MM-DD' (or longer) -> [y, m, d], or null */
export function parseDate(value: any): [number, number, number] | null {
  if (typeof value !== "string" || value.length < 10) return null;
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(value);
  if (!m) return null;
  const y = +m[1], mo = +m[2], d = +m[3];
  const check = new Date(Date.UTC(y, mo - 1, d));
  if (check.getUTCMonth() !== mo - 1 || check.getUTCDate() !== d) return null;
  return [y, mo, d];
}

const dayNumber = (p: [number, number, number]) => Date.UTC(p[0], p[1] - 1, p[2]) / 86400000;

/* the Korean day of the week of a date ('월'…'일'); today's when none is given */
export function weekday(value?: any): string {
  const d = parseDate(value === undefined ? todayIso() : value);
  if (!d) return "";
  return "일월화수목금토"[new Date(Date.UTC(d[0], d[1] - 1, d[2])).getUTCDay()];
}

/* '2026-12-31' -> '12월 31일' (with the year when it is not this year) */
export function kdate(value: any): string {
  const d = parseDate(value);
  if (!d) return value ? String(value) : "";
  if (d[0] !== +todayIso().slice(0, 4)) return `${d[0]}년 ${d[1]}월 ${d[2]}일`;
  return `${d[1]}월 ${d[2]}일`;
}

export function daysUntil(value: any): number | null {
  const d = parseDate(value);
  const t = parseDate(todayIso());
  return d && t ? dayNumber(d) - dayNumber(t) : null;
}

export function dday(value: any): string {
  const n = daysUntil(value);
  if (n === null) return "";
  if (n === 0) return "D-DAY";
  return n > 0 ? `D-${n}` : `D+${-n}`;
}

export function ddayClass(value: any): string {
  const n = daysUntil(value);
  if (n === null) return "";
  if (n < 0) return "due-past";
  if (n <= 3) return "due-soon";
  if (n <= 14) return "due-near";
  return "";
}

function local(moment: Date): string {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: zone, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(moment);
  const get = (type: string) => parts.find((p) => p.type === type)?.value || "";
  return `${kdate(`${get("year")}-${get("month")}-${get("day")}`)} ${get("hour")}:${get("minute")}`;
}

/* UTC '2026-12-03T01:22:00Z' -> local '12월 3일 10:22' */
export function kdatetime(value: any): string {
  if (!value || typeof value !== "string") return "";
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/.test(value)) return value;
  return local(new Date(value));
}

/* any ISO timestamp (Z, an offset, or none = local) -> local '12월 8일 00:10' */
export function kstamp(value: any): string {
  if (!value || typeof value !== "string") return "";
  const m = /^(\d{4}-\d{2}-\d{2})[T ](\d{2}):(\d{2})(?::\d{2}(?:\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?$/.exec(value);
  if (!m) return kdate(value);
  if (!m[4]) return `${kdate(m[1])} ${m[2]}:${m[3]}`;
  return local(new Date(value));
}

/* only http(s) links are links; anything else is '#' */
export function safeUrl(value: any): string {
  if (typeof value === "string" && /^https?:\/\//i.test(value.trim())) return value.trim();
  return "#";
}

/* text in which **phrase** is <strong> (everything else stays text) */
export function emph(value: any): ReactNode {
  const text = value == null ? "" : String(value);
  const out: ReactNode[] = [];
  const re = /\*\*(?=\S)([^\n]+?)(?<=\S)\*\*/g;
  let last = 0;
  let m: RegExpExecArray | null;
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(text.slice(last, m.index));
    out.push(createElement("strong", { key: m.index }, m[1]));
    last = m.index + m[0].length;
  }
  if (last < text.length) out.push(text.slice(last));
  return createElement(Fragment, null, ...out);
}

const trim = (s: string) => s.replace(/\.?0+$/, "");

/* 4,500 / 12.3만 / 1.2억 */
export function ktokens(value: any): string {
  const n = typeof value === "number" ? Math.trunc(value) : parseInt(value, 10);
  if (Number.isNaN(n)) return value == null ? "" : String(value);
  if (n < 10000) return n.toLocaleString("en-US");
  if (n < 100000000) return trim(halfEven(n, 1000, 1)) + "만";
  return trim(halfEven(n, 1000000, 2)) + "억";
}

/* n / (step * 10^digits) with `digits` decimals, a tie going to the even digit as Python's format does */
function halfEven(n: number, step: number, digits: number): string {
  let units = Math.floor(n / step);
  const rest = n - units * step;
  if (rest * 2 > step || (rest * 2 === step && units % 2 === 1)) units += 1;
  const scale = 10 ** digits;
  return `${Math.floor(units / scale)}.${String(units % scale).padStart(digits, "0")}`;
}

export function groupInt(value: any): string {
  const n = typeof value === "number" ? Math.trunc(value) : parseInt(value, 10);
  if (Number.isNaN(n)) return value == null ? "" : String(value);
  return n.toLocaleString("en-US");
}

/* Jinja's truncate: whole words, '...' at the end, and 5 characters of leeway */
export function truncate(value: any, length = 255): string {
  const s = value == null ? "" : String(value);
  if (s.length <= length + 5) return s;
  const cut = s.slice(0, length - 3);
  const space = cut.lastIndexOf(" ");
  return (space >= 0 ? cut.slice(0, space) : cut) + "...";
}
