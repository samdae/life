/* 질문 (/questions): answer a judging question or skip it. A question about a profile field is that
   field's input (core/profile/ui/fields.tsx); one in words is a box. */
import { useEffect, useRef, useState } from "react";
import { FieldInput, rawOf, readField, type Raw } from "../../../core/profile/ui/fields";
import { ProfileGate } from "../../../core/profile/ui/gate";
import { Framed } from "../../../core/web/ui/frame";
import { api, refresh, toast } from "../../../core/web/ui/life";
import { BusyButton, ErrorLine, definePage, has, messageOf, useBusy } from "../../../core/web/ui/page";
import { PendingBanner } from "./parts";

function Question({ c }: { c: any }) {
  const q = c.q;
  const [raw, setRaw] = useState<Raw>(() => (c.field ? rawOf(c.field) : { text: "", picked: [], none: false }));
  const [error, setError] = useState("");
  const [busy, run] = useBusy();
  const later = useRef<any>(null);
  useEffect(() => () => clearTimeout(later.current), []);
  const url = `/api/questions/${encodeURIComponent(q.id)}`;

  async function post(key: string, path: string, body?: any): Promise<boolean> {
    let ok = false;
    await run(key, async () => {
      try {
        await api("POST", url + path, body);
        ok = true;
      } catch (e) {
        setError(messageOf(e));
      }
    });
    return ok;
  }
  async function answer() {
    setError("");
    const value = c.field ? readField(c.field.type, raw) : readField("freetext", raw);
    if (value === null) {
      setError("값을 입력해 주세요. 모르면 건너뛰기를 누르세요.");
      return;
    }
    if (!(await post("answer", "/answer", { value }))) return;
    toast("저장했어요.");
    clearTimeout(later.current);
    later.current = setTimeout(() => refresh(), 500);
  }
  async function dismiss() {
    setError("");
    if (await post("dismiss", "/dismiss")) refresh();
  }

  return (
    <article className="card" data-question="" data-question-id={q.id} data-key={`question-${q.id}`}>
      <h2 className="card-title">{q.text}</h2>
      {(c.item_title || q.why) && (
        <p className="card-why">
          {q.item_id && c.item_title ? <><a href={`/items/${q.item_id}`}>{c.item_title}</a>에 필요해요.</> : q.why}
        </p>
      )}
      {c.field ? (
        <FieldInput f={c.field} raw={raw} onChange={setRaw} prefix={`q${q.id}`} allowUnknown={false} />
      ) : (
        <div className="field" data-field="" data-type="freetext">
          <label className="label" htmlFor={`q${q.id}-text`}>답</label>
          <textarea id={`q${q.id}-text`} rows={3} maxLength={2000} value={raw.text} onChange={(e) => setRaw({ ...raw, text: e.target.value })} />
        </div>
      )}
      <ErrorLine text={error} />
      <div className="actions">
        <BusyButton className="btn btn-primary" data-answer="" busy={busy === "answer"} busyLabel="저장 중…" onClick={answer}>저장</BusyButton>
        <BusyButton className="btn btn-quiet" data-dismiss="" busy={busy === "dismiss"} onClick={dismiss}>건너뛰기</BusyButton>
      </div>
    </article>
  );
}

function Questions({ data }: { data: any }) {
  return (
    <Framed frame={data.frame} plain={(b) => b}>
      <header className="page-head">
        <h1>질문</h1>
        <p className="sub">답하면 그 정보로 다시 판정해요. 모르면 건너뛰어도 돼요.</p>
      </header>
      {!has(data.cards) && <ProfileGate empty={false} share={data.share} />}
      <PendingBanner count={data.pending} />
      {has(data.cards) ? data.cards.map((c: any) => <Question key={c.q.id} c={c} />) : (
        <section className="empty">
          <h2>지금 답할 질문이 없어요</h2>
          <p>판정에 정보가 더 필요하면 여기에 질문이 생겨요. 프로필을 미리 채워 두면 질문이 줄어요.</p>
          <a className="btn" href="/profile">프로필 보기</a>
        </section>
      )}
    </Framed>
  );
}

definePage("questions", Questions);
