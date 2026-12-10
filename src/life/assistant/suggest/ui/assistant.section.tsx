/* 설정 > 비서: how often it speaks first and what it brings. Each choice is saved when it is made; the
   week's count in the card follows once the server has it. */
import { useState } from "react";
import { api, toast } from "../../../core/web/ui/life";
import { ErrorLine, has, messageOf } from "../../../core/web/ui/page";
import { defineSection, useChoice } from "../../../core/web/ui/sections";

function Assistant({ data }: { data: any }) {
  const a = data.assistant;
  const [level, setLevel] = useChoice<string>(a ? a.level : "");
  const [kinds, setKinds] = useChoice<string[]>(a ? a.kinds : []);
  const [error, setError] = useState("");
  if (!has(a)) return null;
  async function save(body: any, said: string) {
    setError("");
    try {
      await api("POST", "/api/prefs/nudge", body);
      toast(said); /* the week's count follows when the shell draws the page again by itself */
    } catch (e) {
      setError(messageOf(e));
    }
  }
  function pickLevel(value: string) {
    setLevel(value);
    save({ level: value }, value === "off" ? "비서가 먼저 말 걸지 않을게요." : "바꿨어요.");
  }
  function pickKind(value: string, on: boolean) {
    const next = a.kind_choices.map((c: any) => c[0]).filter((k: string) => (k === value ? on : kinds.includes(k)));
    setKinds(next);
    save({ kinds: next }, "바꿨어요.");
  }
  return (
    <section className="card" id="assistant" aria-labelledby="h-assistant" data-nudge-panel="">
      <h2 id="h-assistant">비서</h2>
      <p className="card-why">비서가 먼저 채팅으로 도움이 될 만한 걸 가져와요. 하루에 한 번 넘지 않고, 밤 9시부터 아침 8시까지는 보내지 않아요. 답이 없거나 ‘덜 자주’를 누르면 알아서 줄여요.</p>
      <fieldset>
        <legend className="label">얼마나 자주</legend>
        <div className="segmented">
          {a.levels.map(([value, label]: [string, string]) => (
            <label key={value}><input type="radio" name="nudge_level" value={value} checked={level === value} onChange={() => pickLevel(value)} /><span>{label}</span></label>
          ))}
        </div>
      </fieldset>
      <p className="hint">가끔은 일주일에 2번, 보통은 4번, 자주는 매일까지예요. 지금은 일주일에 {a.cap}번까지 보내요.</p>
      <fieldset>
        <legend className="label">무엇을 가져올까요</legend>
        <div className="chips">
          {a.kind_choices.map(([value, label]: [string, string]) => (
            <label key={value} className="pick"><input type="checkbox" name="nudge_kind" value={value} checked={kinds.includes(value)} onChange={(e) => pickKind(value, e.target.checked)} /><span>{label}</span></label>
          ))}
        </div>
      </fieldset>
      <ErrorLine text={error} />
    </section>
  );
}

defineSection("settings", "assistant", Assistant);
