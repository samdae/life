/* One input for a profile field (core/profile/view.field_view), and reading it in the shape the server
   expects. An empty input means "unknown" and is read as null. Shared by 프로필 and 정부 혜택's
   questions. The input's state is the text or choice as it is on screen (`Raw`); readField turns it
   into the value. */

import { groupInt } from "../../web/ui/fmt";

const INTEGER = /^-?\d+$/;

/* what is on screen: a choice ("true"/"false"/"" for bool), the ticked options, or the typed text;
   `none`: 자녀 없음 is ticked */
export type Raw = { text: string; picked: string[]; none: boolean };

export function rawOf(f: any): Raw {
  if (f.type === "bool") return { text: f.bool_choice, picked: [], none: false };
  if (f.type === "multichoice") return { text: "", picked: Array.isArray(f.value) ? f.value.slice() : [], none: false };
  if (f.type === "choice") return { text: f.value == null ? "" : String(f.value), picked: [], none: false };
  return { text: f.display || "", picked: [], none: !!f.none_checked };
}

function number(raw: string): number | string {
  const clean = raw.replace(/[,\s]/g, "");
  return INTEGER.test(clean) ? Number(clean) : raw;
}

export function readField(type: string, raw: Raw): any {
  if (type === "bool") return raw.text === "" ? null : raw.text === "true";
  if (type === "multichoice") return raw.picked.length ? raw.picked : null;
  if (type === "choice") return raw.text || null;
  if (type === "int" || type === "year" || type === "money") {
    const text = raw.text.trim();
    return text ? number(text) : null;
  }
  if (type === "date" || type === "month") return raw.text || null;
  if (type === "text" || type === "freetext") return raw.text.trim() || null;
  if (type === "yearlist" || type === "intlist") {
    if (raw.none) return [];
    const text = raw.text.trim();
    if (!text) return null;
    const parts: any[] = text.split(/[,\s]+/).filter(Boolean).map((p) => (INTEGER.test(p) ? Number(p) : p));
    if (parts.every((p) => typeof p === "number")) return parts.sort((a, b) => a - b);
    return text;
  }
  return null;
}

/* the value as it is shown again once saved (money gets thousands separators) */
export function shownRaw(type: string, raw: Raw, value: any): Raw {
  if (type === "money" && typeof value === "number") return { ...raw, text: groupInt(value) };
  return raw;
}

function HouseholdBadge({ f }: { f: any }) {
  return f.household ? <> <span className="badge badge-blue" title="가족이 함께 쓰는 칸이에요">우리 집</span></> : null;
}

export function FieldInput({ f, raw, onChange, error, prefix = "f", allowUnknown = true, initial }: {
  f: any; raw: Raw; onChange: (raw: Raw) => void; error?: string; prefix?: string; allowUnknown?: boolean; initial?: string;
}) {
  const fid = `${prefix}-${f.key}`;
  const set = (patch: Partial<Raw>) => onChange({ ...raw, ...patch });
  let body;
  if (f.type === "bool") {
    body = (
      <fieldset className="choice-row">
        <legend>{f.label}<HouseholdBadge f={f} /></legend>
        {f.help && <p className="hint">{f.help}</p>}
        <div className="segmented">
          {[["true", "예"], ["false", "아니오"], ...(allowUnknown ? [["", "모름"]] : [])].map(([value, label]) => (
            <label key={value}><input type="radio" name={fid} value={value} checked={raw.text === value} onChange={() => set({ text: value })} /><span>{label}</span></label>
          ))}
        </div>
      </fieldset>
    );
  } else if (f.type === "multichoice") {
    body = (
      <fieldset className="choice-row">
        <legend>{f.label}<HouseholdBadge f={f} /></legend>
        {f.help && <p className="hint">{f.help}</p>}
        <div className="checks">
          {f.options.map((opt: string) => (
            <label key={opt} className="check"><input type="checkbox" name={fid} value={opt} checked={raw.picked.includes(opt)}
              onChange={(e) => set({ picked: e.target.checked ? [...raw.picked, opt] : raw.picked.filter((p) => p !== opt) })} /><span>{opt}</span></label>
          ))}
        </div>
      </fieldset>
    );
  } else {
    const text = (e: any) => set({ text: e.target.value });
    let input;
    if (f.type === "choice") {
      input = (
        <select id={fid} name={fid} value={raw.text} onChange={text}>
          <option value="">{allowUnknown ? "모름" : "선택하세요"}</option>
          {f.options.map((opt: string) => <option key={opt} value={opt}>{opt}</option>)}
        </select>
      );
    } else if (f.type === "text") {
      input = <textarea id={fid} name={fid} rows={3} value={raw.text} onChange={text} />;
    } else if (f.type === "date" || f.type === "month") {
      input = <input id={fid} name={fid} type={f.type} value={raw.text} onChange={text} />;
    } else if (f.type === "int" || f.type === "year") {
      input = <input id={fid} name={fid} type="number" inputMode="numeric" step="1" value={raw.text} onChange={text} />;
    } else if (f.type === "money") {
      input = (
        <input id={fid} name={fid} type="text" inputMode="numeric" autoComplete="off" placeholder="숫자만 입력" value={raw.text} onChange={text}
          onBlur={() => { const v = readField("money", raw); if (typeof v === "number") set({ text: groupInt(v) }); }} />
      );
    } else {
      input = (
        <>
          <input id={fid} name={fid} type="text" inputMode="numeric" autoComplete="off" placeholder="쉼표로 구분 (예: 2015, 2019)" value={raw.text}
            disabled={f.children_toggle && raw.none} onChange={text} />
          {f.children_toggle && (
            <label className="check check-inline"><input type="checkbox" data-none-toggle="" checked={raw.none}
              onChange={(e) => set({ none: e.target.checked, text: e.target.checked ? "" : raw.text })} /><span>자녀 없음</span></label>
          )}
        </>
      );
    }
    body = (
      <>
        <label htmlFor={fid} className="label">{f.label}{f.unit && <> <span className="unit">({f.unit})</span></>}<HouseholdBadge f={f} /></label>
        {f.help && <p className="hint" id={`${fid}-hint`}>{f.help}</p>}
        {input}
      </>
    );
  }
  return (
    <div className="field" data-field="" data-key={f.key} data-type={f.type} data-initial={initial ?? f.initial_json}>
      {body}
      <p className="error" role="alert" data-error-for={f.key} hidden={!error}>{error}</p>
    </div>
  );
}

