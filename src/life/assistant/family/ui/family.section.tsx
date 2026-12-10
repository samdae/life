/* 설정 > 가족 (invite, cancel, remove: the admin) and 설정 > 계정 (my name, my password). The invitation
   link just made is kept while the page is shown: no later answer of the server holds it. */
import { useRef, useState } from "react";
import { Badge } from "../../../core/web/ui/badge";
import { kdatetime } from "../../../core/web/ui/fmt";
import { api, confirm, refresh, toast } from "../../../core/web/ui/life";
import { BusyButton, ErrorLine, has, messageOf, useBusy } from "../../../core/web/ui/page";
import { defineSection } from "../../../core/web/ui/sections";

/* One request with its button busy; when it went through, the page is shown again with what the
   server has now, once the button is itself again. */
function useSend(setError: (s: string) => void) {
  const [busy, run] = useBusy();
  async function send(key: string, request: () => Promise<any>) {
    setError("");
    let ok = false;
    await run(key, async () => {
      try {
        await request();
        ok = true;
      } catch (e) {
        setError(messageOf(e));
      }
    });
    if (ok) refresh();
  }
  return [busy, send, run] as const;
}

function Family({ data }: { data: any }) {
  const family = data.family;
  const [error, setError] = useState("");
  const [link, setLink] = useState("");
  const [busy, send, run] = useSend(setError);
  const nameRef = useRef<HTMLInputElement>(null);
  const linkRef = useRef<HTMLInputElement>(null);

  async function invite(event: any) {
    event.preventDefault();
    const form = event.currentTarget;
    const name = nameRef.current!.value.trim();
    setError("");
    await run("invite", async () => {
      try {
        const result = await api("POST", "/api/family/invites", { name });
        setLink(result.url);
        form.reset();
        toast("초대 링크를 만들었어요.");
      } catch (e) {
        setError(messageOf(e));
      }
    });
  }
  async function copy() {
    try {
      await navigator.clipboard.writeText(link);
      toast("복사했어요.");
    } catch (e) {
      linkRef.current && linkRef.current.select();
      toast("길게 눌러 복사해 주세요.");
    }
  }
  async function remove(m: any) {
    setError("");
    const ok = await confirm(`${m.name}을(를) 가족에서 뺄까요? 로그인과 알림이 끊기고, 그 사람의 기록은 남아요.`, { ok: "빼기", danger: true });
    if (ok) send(`member-${m.id}`, () => api("POST", `/api/family/members/${m.id}/remove`));
  }

  return (
    <section className="card" id="family" aria-labelledby="h-family" data-family-panel="">
      <h2 id="h-family">가족</h2>
      <p className="card-why">가족이 각자 로그인해서 써요. 프로필·채팅·혜택·알림은 사람마다 따로고, 사는 곳·집·가구 소득 같은 집 정보와 ‘같이 쓰기’로 둔 앱은 함께 봐요. 프로필을 {data.least_percent}% 넘게 채운 사람부터 혜택을 찾아 드려요.</p>
      <ul className="rows">
        {family.members.map((m: any) => (
          <li key={m.id} className="drow" data-key={`member-${m.id}`}><div className="drow-body member-row">
            <span className="member-text">
              <span className="list-main">{m.name}{m.is_me && <> <span className="meta-text">(나)</span></>}{m.is_admin && <> <Badge text="관리자" kind="blue" /></>}</span>
              <span className="list-sub">프로필 {m.percent}% · {m.enough ? "혜택 찾는 중" : "아직 혜택을 찾지 않아요"}</span>
            </span>
            {family.me.is_admin && !m.is_me && !m.is_admin && (
              <BusyButton className="btn btn-sm" data-member-remove={m.id} data-name={m.name} busy={busy === `member-${m.id}`} onClick={() => remove(m)}>빼기</BusyButton>
            )}
          </div></li>
        ))}
      </ul>
      {family.me.is_admin && (
        <>
          <form className="invite-form" data-invite-form="" onSubmit={invite}>
            <label className="label" htmlFor="invite-name">새 가족 초대</label>
            <div className="invite-line">
              <input ref={nameRef} id="invite-name" name="name" type="text" maxLength={20} required placeholder="이름이나 별명" />
              <BusyButton type="submit" className="btn btn-primary" busy={busy === "invite"} busyLabel="만드는 중…">링크 만들기</BusyButton>
            </div>
          </form>
          <div className={`invite-result${link ? " is-editing" : ""}`} data-invite-result="" hidden={!link}>
            <p className="note">이 링크를 보내 주세요. {family.invite_days}일 동안 한 번만 쓸 수 있고, 이 화면을 벗어나면 다시 볼 수 없어요. 밖에서 열려면 Cloudflare Access에 그 사람의 이메일도 넣어야 해요.</p>
            <div className="invite-line">
              <input ref={linkRef} type="text" readOnly data-invite-url="" aria-label="초대 링크" value={link} />
              <button type="button" className="btn" data-invite-copy="" onClick={copy}>복사</button>
            </div>
          </div>
          {has(family.invites) && (
            <ul className="rows">
              {family.invites.map((i: any) => (
                <li key={i.id} className="drow" data-key={`invite-${i.id}`}><div className="drow-body member-row">
                  <span className="member-text"><span className="list-main">{i.name} 초대</span><span className="list-sub">{kdatetime(i.expires_at)}까지 · 아직 안 씀</span></span>
                  <BusyButton className="btn btn-sm" data-invite-cancel={i.id} busy={busy === `invite-${i.id}`}
                    onClick={() => send(`invite-${i.id}`, () => api("POST", `/api/family/invites/${i.id}/cancel`))}>취소</BusyButton>
                </div></li>
              ))}
            </ul>
          )}
        </>
      )}
      <ErrorLine text={error} />
    </section>
  );
}

function Account({ data }: { data: any }) {
  const me = data.family.me;
  const [error, setError] = useState("");
  const [busy, send, run] = useSend(setError);
  const nameRef = useRef<HTMLInputElement>(null);

  function rename(event: any) {
    event.preventDefault();
    send("name", () => api("POST", "/api/family/me/name", { name: nameRef.current!.value }));
  }
  async function password(event: any) {
    event.preventDefault();
    const form = event.currentTarget;
    const get = (n: string) => (form.querySelector(`input[name=${n}]`) as HTMLInputElement).value;
    setError("");
    if (get("password") !== get("password2")) {
      setError("두 번 적은 새 비밀번호가 달라요.");
      return;
    }
    await run("password", async () => {
      try {
        await api("POST", "/api/family/me/password", { current: get("current"), password: get("password") });
        form.reset();
        toast("비밀번호를 바꿨어요.");
      } catch (e) {
        setError(messageOf(e));
      }
    });
  }

  return (
    <section className="card" id="account" aria-labelledby="h-account" data-account-panel="">
      <h2 id="h-account">계정</h2>
      <p className="card-why">{me.name}(으)로 로그인했어요.</p>
      <form className="account-form" data-name-form="" onSubmit={rename}>
        <label className="label" htmlFor="my-name">내 이름</label>
        <div className="invite-line">
          <input key={me.name} ref={nameRef} id="my-name" name="name" type="text" maxLength={20} required defaultValue={me.name} autoComplete="nickname" />
          <BusyButton type="submit" className="btn" busy={busy === "name"}>이름 바꾸기</BusyButton>
        </div>
      </form>
      <details className="account-password">
        <summary>비밀번호 바꾸기</summary>
        <form className="account-form" data-password-form="" onSubmit={password}>
          <label className="label" htmlFor="pw-current">지금 비밀번호</label>
          <input id="pw-current" name="current" type="password" autoComplete="current-password" required />
          <label className="label" htmlFor="pw-new">새 비밀번호</label>
          <input id="pw-new" name="password" type="password" autoComplete="new-password" required />
          <label className="label" htmlFor="pw-new2">새 비밀번호 한 번 더</label>
          <input id="pw-new2" name="password2" type="password" autoComplete="new-password" required />
          <BusyButton type="submit" className="btn btn-primary" busy={busy === "password"} busyLabel="바꾸는 중…">바꾸기</BusyButton>
        </form>
        <p className="hint">바꾸면 다른 기기에서는 다시 로그인해야 해요. 비밀번호를 잊으면 관리자가 PC에서 <code>scripts\life.ps1 set-password --member {me.id}</code> 로 새로 정해 줄 수 있어요.</p>
      </details>
      <ErrorLine text={error} />
      <form method="post" action="/logout"><button type="submit" className="btn">로그아웃</button></form>
    </section>
  );
}

defineSection("settings", "family", Family);
defineSection("settings", "account", Account);
