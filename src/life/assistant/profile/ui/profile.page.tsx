/* 프로필 (/profile): the member's own fields in groups; 저장 sends only the fields that changed (an
   empty input is sent as null: unknown). docs/impl/44-assistant-profile.md */
import { useEffect, useRef, useState } from "react";
import { FieldInput, rawOf, readField, shownRaw, type Raw } from "../../../core/profile/ui/fields";
import { api, toast } from "../../../core/web/ui/life";
import { BusyButton, definePage, messageOf, useBusy } from "../../../core/web/ui/page";

function Profile({ data }: { data: any }) {
  const groups: any[] = data.groups;
  const all = groups.flatMap((g) => g.fields);
  const given = JSON.stringify(all.map((f) => [f.key, f.initial_json]));
  const [raws, setRaws] = useState<Record<string, Raw>>(() => Object.fromEntries(all.map((f) => [f.key, rawOf(f)])));
  const [initials, setInitials] = useState<Record<string, string>>(() => Object.fromEntries(all.map((f) => [f.key, f.initial_json])));
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [msg, setMsg] = useState("");
  const [share, setShare] = useState<any>({ ...data.share, text: data.share_text });
  const [busy, run] = useBusy();
  const form = useRef<HTMLFormElement>(null);

  /* the server's values changed (the member's data, said in the chat): fields not touched take them */
  useEffect(() => {
    setRaws((old) => Object.fromEntries(all.map((f) => {
      const mine = old[f.key];
      const untouched = !mine || JSON.stringify(readField(f.type, mine)) === initials[f.key];
      return [f.key, untouched ? rawOf(f) : mine];
    })));
    setInitials(Object.fromEntries(all.map((f) => [f.key, f.initial_json])));
    setShare({ ...data.share, text: data.share_text });
  }, [given]); // eslint-disable-line react-hooks/exhaustive-deps

  function showErrors(found: Record<string, string>) {
    setErrors(found);
    const first = Object.keys(found)[0];
    const box = first && form.current ? form.current.querySelector<HTMLElement>(`[data-error-for="${first}"]`) : null;
    if (!box) return;
    const details = box.closest("details");
    if (details) details.open = true;
    requestAnimationFrame(() => {
      const input = box.closest("[data-field]")?.querySelector<HTMLElement>("input, select, textarea");
      if (input) input.focus();
      box.scrollIntoView({ block: "center" });
    });
  }

  async function save(event: any) {
    event.preventDefault();
    setErrors({});
    setMsg("");
    const changes: Record<string, any> = {};
    for (const f of all) {
      const value = readField(f.type, raws[f.key]);
      if (JSON.stringify(value) !== initials[f.key]) changes[f.key] = value;
    }
    const keys = Object.keys(changes);
    if (!keys.length) {
      setMsg("바꾼 내용이 없어요.");
      return;
    }
    let result: any;
    try {
      result = await run("save", () => api("PUT", "/api/profile", { values: changes }));
    } catch (e: any) {
      if (e && e.data && e.data.errors) {
        showErrors(e.data.errors);
        setMsg("입력한 값을 확인해 주세요.");
      } else {
        setMsg(messageOf(e));
      }
      return;
    }
    if (result === undefined) return;
    const saved = (result && result.saved) || {};
    const byKey = Object.fromEntries(all.map((f) => [f.key, f]));
    setInitials((old) => {
      const next = { ...old };
      for (const key of keys) {
        const value = key in saved ? saved[key] : changes[key];
        next[key] = JSON.stringify(value === undefined ? null : value);
      }
      return next;
    });
    setRaws((old) => {
      const next = { ...old };
      for (const key of keys) next[key] = shownRaw(byKey[key].type, old[key], key in saved ? saved[key] : changes[key]);
      return next;
    });
    if (result && result.share) setShare(result.share);
    setMsg(`${keys.length}개 항목을 저장했어요.`);
    toast("저장했어요.");
  }

  return (
    <>
      <header className="page-head">
        <h1>프로필</h1>
        <p className="sub">입력한 만큼만 판정에 써요. 비워 둔 칸은 ‘모름’으로 다뤄요.</p>
        <p className="sub">말로 채우려면 <a href="/chat">채팅</a>에 내 상황을 적어 주세요.</p>
      </header>
      {data.welcome ? (
        <p className="notice"><strong>{data.member_name}님, 반가워요.</strong> 먼저 나에 대한 정보를 채워 주세요. 내 정보를 {data.least_percent}% 넘게 채우면 그때부터 받을 수 있는 혜택을 찾아 드려요.</p>
      ) : data.profile_empty ? (
        <p className="notice">아직 입력한 정보가 없어요. 기본 항목부터 채워 보세요. 한 번에 다 채우지 않아도 괜찮아요.</p>
      ) : null}
      <section className="card share-card" aria-label="채운 정도" data-share="">
        <p className="progress-line"><progress max={100} value={share.percent} data-share-bar="" /><span data-share-pct="">내 정보 {share.percent}%</span></p>
        <p className="card-why" data-share-text="">{share.text}</p>
        {data.family_size > 1 && <p className="hint"><span className="badge badge-blue">우리 집</span> 칸은 가족이 함께 써요. 누가 고쳐도 가족 모두에게 바뀌고, 위 비율에는 들어가지 않아요.</p>}
      </section>
      <form ref={form} id="profile-form" noValidate onSubmit={save}>
        {groups.map((g, i) => {
          const filled = g.fields.filter((f: any) => readField(f.type, raws[f.key]) !== null).length;
          return (
            <details key={g.key} className="group" data-group={g.key} open={i === 0 ? true : undefined}>
              <summary><span>{g.label}</span> <span className="count" data-group-count="">{filled}/{g.fields.length}</span></summary>
              <div className="group-body">
                {g.fields.map((f: any) => (
                  <FieldInput key={f.key} f={f} raw={raws[f.key]} initial={initials[f.key]} error={errors[f.key]}
                    onChange={(raw) => setRaws((old) => ({ ...old, [f.key]: raw }))} />
                ))}
              </div>
            </details>
          );
        })}
        <div className="savebar">
          <p className="savebar-msg" role="status" data-save-msg="">{msg}</p>
          <BusyButton type="submit" className="btn btn-primary" busy={busy === "save"} busyLabel="저장 중…">저장</BusyButton>
        </div>
      </form>
    </>
  );
}

definePage("profile", Profile);
