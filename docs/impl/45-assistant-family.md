# 45. Assistant: the family

Code: `life/assistant/family/` · Tests: `tests/assistant/family/`

Joining the family with an invitation link, the 가족 card of 설정 (members and invitations, the admin's
tools) and the 계정 card (one's own name and password). The data and its rules are core: members,
invitations and household marks in `life.core.family`, passwords, sessions and the rate limit in
`life.core.auth` (chapter 10). The login page is the shell's (chapter 12). This domain is the screens
and what can be done on them.

## 1. Modules

| File | What | Names |
|---|---|---|
| `routes.py` | `/join/{token}`, the family API, the 설정 sections `family` and `account` | `router` |
| `actions.py` | The five things a member can do here (section 5) | `invite`, `cancel_invite`, `remove_member`, `rename_me`, `change_password` |
| `views.py` | What 설정 > 가족 shows; no HTTP | `family_view(me_conn, member)`, `member_profile(me_conn, member_id)` |
| `templates/join.html` | The page behind an invitation link | |
| `templates/_settings_family.html`, `_settings_account.html` | The two cards of 설정 | |
| `static/family.js` | Their script, a part of `Life.page("settings")` | |

No other domain calls into this one. The family's tables are in `me.db` (`members`, `invites`,
chapter 10); a member's connection has that file attached, so the actions reach them through
`ctx.me`. The join routes, which have no member yet, open the family's file alone
(`server.family_db`).

## 2. Joining (`/join/{token}`)

Public without a session. Not an action: whoever opens the link is not a member yet.

- `GET` shows `join.html` (a bare page) with the invitation's name filled in, or a "이 초대 링크는 쓸 수
  없어요." card with 404 when the link is unknown, used, canceled or older than
  `family.INVITE_DAYS` (3).
- `POST` takes the form's `name` (1 to 20 characters), `password` and `password2` (the length rule
  of `auth.validate_new_password`; "두 번 적은 비밀번호가 달라요." when they differ; 400 with the form
  again). Then `family.claim_invite` (one atomic update: a link joins once even when sent twice),
  `add_member`, `set_invite_member`, `auth.set_password`, the member's own file
  (`connect_member(id).close()`), `touch_login`, and 303 to `/profile?welcome=1` with the new
  member's cookie (chapter 44 greets them).

## 3. 설정 > 가족 and 계정

`registry.add_settings_section("family", 20, "_settings_family.html", _settings, script="family.js")`
and `("account", 120, "_settings_account.html", script="family.js")`. Both draw from the names the
first one gives: `family = views.family_view(ctx.me, member)` and `least_percent`.

`family_view`: `members` (`{id, name, is_admin, is_me, percent, enough, last_login_at, has_password}`;
`percent` and `enough` from each member's own profile, `fields.completeness`: the 30% rule), `me`,
`invite_days`, and for the admin the open `invites`. `member_profile` reads another member's profile
from their own file.

- 가족 (`#family`, `data-family-panel`): what is each person's and what is shared; a row per member
  (name, (나), a 관리자 badge, "프로필 P% · 혜택 찾는 중" or "아직 혜택을 찾지 않아요"). For the admin: a
  빼기 button on the others (`Life.confirm`, danger), 새 가족 초대 (a name, 링크 만들기: the link in a
  read-only input with 복사, and the note that it works `invite_days` days, once, is not shown again
  and needs the person's email in Cloudflare Access to open from outside), and the open invitations
  with 취소.
- 계정 (`#account`, `data-account-panel`): "<name>(으)로 로그인했어요.", 내 이름 with 이름 바꾸기, a
  closed 비밀번호 바꾸기 (`current`, `password`, `password2`; the two new ones are compared in
  `family.js`; the hint names `scripts\life.ps1 set-password --member <id>` for a forgotten one) and
  로그아웃.
- The rows that come and go carry a key for the shell's redraw in place: `data-key="member-<id>"`,
  `data-key="invite-<id>"`.

`static/family.js` registers `Life.page("settings", { mount(root), update(root), unmount() })`. Its
two listeners (`submit`, `click`) sit on the page's root and find a card's elements when something in
it is pressed, so a card the shell drew again in place needs no binding again; `unmount` takes them
off. It posts to the API below.

- 취소, 빼기 and 이름 바꾸기 ask for the page again (`Life.refresh()`) when the request went through:
  after `Life.busy` is over, never inside its work.
- 링크 만들기 and 비밀번호 바꾸기 ask for no redraw (a toast; the forms are emptied).
- **The link just made** is the one thing the script keeps while the page is shown, because no later
  answer of the server holds it. While it is up the box has the class `is-editing`, so the shell does
  not draw the page again by itself (the new invitation shows in the list at the next redraw, as
  before); and `update` puts the link back into a card that was drawn again. It is dropped when the
  page is left.

## 4. API

Every address keeps its body and answer; each calls its action (section 5).

| Address | Body | Answer |
|---|---|---|
| `POST /api/family/invites` | `{name}` | `{ok, url, days}`: a one-time link `/join/<token>` good for 3 days, under `public_url` when life has one, else under the address the request came to. Only the token's hash is kept, so the link is shown once. 403 unless the admin; 400 "이름은 1~20자로 적어 주세요." |
| `POST /api/family/invites/{id}/cancel` | | `{ok}` (also for one that is not open any more). 403 unless the admin |
| `POST /api/family/members/{id}/remove` | | `{ok}`. 403 unless the admin; 404 "그 구성원을 찾을 수 없어요." for no active member of that id; 400 "자기 자신은 뺄 수 없어요.", 400 "관리자는 뺄 수 없어요." |
| `POST /api/family/me/name` | `{name}` | `{ok, name}`; 400 for a name outside 1 to 20 characters |
| `POST /api/family/me/password` | `{current, password}` | `{ok}` and a new session cookie for this device. 400 "지금 비밀번호가 맞지 않아요.", 400 when the new one is too short, 429 "여러 번 틀렸어요. 15분 뒤에 다시 시도하세요." |

`family.remove_member`: status `removed`, `session_epoch` moves on (their sessions end), their push
devices and item marks are deleted; their file and their apps stay.

## 5. Actions (`actions.py`)

| Key | Arguments | Who | Confirm | What |
|---|---|---|---|---|
| `family.invite` | `name` | the admin | card | A one-time link. Result `{ok, path, url, days}`: `path` is `/join/<token>`; `url` is the whole address when life has a `public_url`, else `None` (the route completes it from its request) |
| `family.invite_cancel` | `invite_id?` or `name?` | the admin | card | By number (the screen): ok whether or not it was still open. By name (the chat): every open invitation for that name; 404 "그 초대를 찾을 수 없어요." when there is none |
| `family.member_remove` | `member_id?` or `name?` | the admin | type_name: the member's name | The member can no longer log in. By name, two members of one name are refused ("같은 이름이 여럿이에요. 설정 화면에서 골라 주세요.") |
| `family.rename_me` | `name` | anyone | card | One's own name |
| `family.password` | `passwords?` `{current, password}` | anyone | secret, `where="/settings#account"` | One's own password. Never through the chat or a model: the chat gives a link to the card |

- **Removing a member, screen and chat.** The action wants the member's name typed. The chat has the
  admin type it on the card. The screen's button asked "<name>을(를) 가족에서 뺄까요?" in a dialog
  instead and sends no body, so its route looks the name up and passes it as `typed`: the address and
  its answer are what they were, and the checks (admin, an active member, not oneself, not the owner)
  are the action's either way.
- **The password** is `secret=True`: `actions.run(..., source="chat")` is refused ("이 일은 화면에서 직접
  해 주세요."), the catalog shows the model no arguments, and `actions.describe` gives the screen's
  link with "비밀번호는 설정 화면의 '계정'에서 직접 바꿔요. 채팅에는 비밀번호를 적지 마세요.". The two
  passwords travel in one object, not as `str` arguments, because `life.core.actions` trims a `str`
  and a password must arrive as typed.
- **Wrong guesses** of the present password are counted like login failures (`auth.record_failure`,
  five in 15 minutes, then 429): against the member (`member:<id>`) and against the address the
  request came from (`ctx.address`, which `Ctx.of` reads from the request: chapter 10), which is the
  login's own counter. The address is not an argument, so a caller of the generic
  `POST /api/actions/family.password` cannot name one: it cannot get around the limit or shut
  someone else's address. Outside a request (a worker, a command) only the member is counted.
- After the change every session of the member ends (`session_epoch`). The screen's route sets a new
  cookie for the device that asked; the generic address does not, so that device logs in again.
- The invitation link is in the action's result and nowhere else. For the chat the action has an
  `outcome` (chapter 10): the line "초대 링크를 만들었어요. N일 동안 한 번만 쓸 수 있고, 링크는 만든 그때만
  보여요." and the link as `once` (the whole address when life has a `public_url`, else the path,
  which the page completes with its own origin). The chat shows it in a sheet at that moment and
  keeps it in neither the turn nor a prompt (chapter 41, section 4).

## 6. Tests

- `test_family_web.py`: who logs in, the invitation link and joining, what each member sees (apps,
  chat, reminders, the household), the family API by its addresses, the admin's model usage card.
- `test_family_actions.py`: each action through its address and through
  `actions.run(..., source="chat")`; that the chat is refused the password while the screen still
  changes it; the rate limit; a password with spaces at its ends.
- `test_family_views.py`: the 가족 card's names.
- `conftest.py`: `wife` (a member who is not the admin), `her` (her logged-in client).
