# 44. Assistant: the profile page

Code: `life/assistant/profile/` · Tests: `tests/assistant/profile/`

The form where a member writes down their situation, saving it, and the 내 정보 card of 설정. The
profile itself (the fields, their checks, the tables, the 30% rule) is core data: `life.core.profile`
(chapter 10). This domain is only its screen. Filling the profile by talking is the chat's
(chapter 41).

## 1. Modules

| File | What |
|---|---|
| `routes.py` | `GET /profile`, `PUT /api/profile`, the 설정 section `me` (`router`; no other public name) |
| `templates/profile.html` | The page: the 채운 정도 card and the form |
| `templates/_settings_me.html` | 설정 > 내 정보 |
| `static/profile.js` | The page's script |

From core it uses `fields` (`GROUPS`, `INPUT_FIELDS`, `FIELD_BY_KEY`, `validate_value`, `completeness`,
`BENEFIT_MIN_SHARE`), `repo` (`get_profile`, `set_profile_values`, `profile_hash`), `view`
(`profile_groups`, `share_text`), the macro `field_input` in `core/profile/templates/_profile.html`
and `core/profile/static/fields.js` (reading one input; shared with the benefits' questions page).

## 2. The page (`GET /profile`)

Under the 설정 tab. `profile.html` shows:

- a line pointing to the chat ("말로 채우려면 채팅에 내 상황을 적어 주세요");
- a notice: with `?welcome=1` (where joining the family lands, chapter 45) "<name>님, 반가워요. … 내
  정보를 30% 넘게 채우면 그때부터 받을 수 있는 혜택을 찾아 드려요."; else, for an empty profile, "아직
  입력한 정보가 없어요. …";
- the 채운 정도 card (`data-share`): a `<progress>` over the member's personal fields, "내 정보 P%" and
  `view.share_text(share)`: "혜택을 찾고 있어요. 더 채울수록 판정이 정확해져요." or "30%부터 혜택을
  찾아요. N개만 더 채우면 돼요.". With two or more members a hint says that the 우리 집 fields are the
  family's and do not count;
- the form (`#profile-form`): one `<details class="group" data-group>` per group of `fields.GROUPS`
  with its count "filled/total" (the first one open), an input per field of `fields.INPUT_FIELDS` by
  type (`field_input`), and the save bar. Money inputs take digits and commas;
  `children_birth_years` has a "자녀 없음" box that sends `[]`. Every field can be left empty (unknown).

The route passes `groups` (`view.profile_groups`), `profile_empty`, `welcome`, `share`
(`fields.completeness`), `share_text`, `least_percent` and `family_size`.

## 3. Saving (`PUT /api/profile`)

| Address | Body | Answer |
|---|---|---|
| `PUT /api/profile` | `{values: {key: value\|null}}` | `{ok: true, profile_hash, errors: {}, saved: {key: value}, share: {percent, enough, text}}`. When any value is wrong nothing is saved: HTTP 400 `{ok: false, error: "입력한 값을 확인해 주세요.", errors: {key: message}, profile_hash}`. 400 without a `values` object |

Each key must be a field (`fields.FIELD_BY_KEY`, else "알 수 없는 항목이에요.") and each value passes
`fields.validate_value`; `null` clears a value (unknown). `repo.set_profile_values` writes them
(source `user`) and closes an open question that asked for one of the keys.

**No action.** This domain registers none in `life.core.actions`: `PUT /api/profile` stays as it is.
The chat already fills the profile its own way, from what the member writes (the values in its
reply, saved with source `chat`; chapter 41), so a sentence and this form reach the same
`repo.set_profile_values`.

## 4. 설정 > 내 정보

`registry.add_settings_section("me", 10, "_settings_me.html", _settings)`: the first card of 설정. It
says what the profile is for and links to `/profile` with "N개 중 M개 채움" (or "아직 비어 있어요") ·
"내 정보 P%" · "혜택을 찾고 있어요" or "30%부터 혜택을 찾아요 (N개 더)". Names: `profile_filled`,
`profile_total`, `share`, `least_percent`.

## 5. The script (`static/profile.js`)

`Life.page("profile", { mount(root), update(root), unmount() })`. One listener, for `submit`, sits on
the page's root; the form and its inputs are found when the form is sent. So nothing is held between
two events, a part of the page the shell drew again in place needs no binding again (`update` binds
nothing), what was typed in the inputs that stayed is kept, and `unmount` takes the listener off.
Because the page's only script has `update`, the shell patches this page in place instead of drawing
it anew (which would close the groups the member opened).

- On submit it reads every `[data-field]` with `LifeFields.read` and sends only the keys whose value
  differs from `data-initial`; with none: "바꾼 내용이 없어요.".
- On success each sent field takes the saved value as its new `data-initial` (money is shown with
  separators, `LifeFields.show`), the groups' counts and the share card are updated from the answer's
  `share`, and "N개 항목을 저장했어요." with a toast. It does not ask for the page again: the shell
  does that by itself when the member's data changed, and brings the same values.
- On a refusal each `errors[key]` is shown in its `[data-error-for]` box, the group is opened and the
  first wrong input gets the focus.

`fields.js` (core) sets its inputs up when it loads: delegated listeners on the document (the 자녀
없음 box, money separators on leaving a field) and one pass that disables the text input beside a
checked box. `mount` and `update` call `LifeFields.init(root)` when `fields.js` offers it, so inputs
that came without a load (a page swapped in, a part drawn again) are set up too.

## 6. Tests

`tests/assistant/profile/test_profile_page.py`: the page and its scripts in order, the welcome
notice, saving (the answer's `share`, a wrong value saves nothing), the 설정 card. It also holds the
rules for the scripts of these four domains (`profile.js`, `settings.js`, `family.js`, `suggest.js`),
read as text since the suite runs no JavaScript: each registers its page with `mount`, `update` and
`unmount`; touches neither `document`, `window` listeners, the address nor `fetch`; listens on the
page's root only and takes every listener off in `unmount`; asks for the page again
(`Life.refresh()`) only after `Life.busy` is over; and the rows that come and go carry `data-key`.
The API's value checks are also in `tests/web/test_api.py` (the shell's).
