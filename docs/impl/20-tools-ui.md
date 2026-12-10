# 20. Tools: the UI kit

Code: `life/tools/ui/`

`life-ui.css` and `life-ui.js`: the components life's pages and app screens share, the gallery at /settings/ui, the theme tokens.

One set of parts for every screen: life's own pages and the screens of the apps the model writes.
A screen differs from another only by its accent colour. Every part is on one page, the UI 모음
(`/settings/ui`), in both themes.

## 1. Files and names

```
life/tools/ui/
  routes.py            GET /settings/ui (the gallery); boot.py loads it
  templates/ui.html    the gallery page
  static/life-ui.css   every token and component
  static/life-ui.js    window.LifeUI: the moving parts (sheets, dialogs, toasts, pickers, charts)
  static/gallery.js    Life.page("ui"): makes the gallery's samples move
```

- The kit has no Python API. What other domains use is the **class names**, the **tokens**
  (`var(--…)`) and **`window.LifeUI`** (`life.ui` inside an app frame). Those are the public names.
- **A name once given stays.** The screens the model wrote for the family's apps are kept in the
  database (`apps.screen_html`), not in the repository, and use these classes and `life.ui` calls;
  so does every domain's page.
  Adding a class, a token or a function is free; renaming or removing one, or changing what a
  function takes or returns, breaks screens no test sees.
- **The two files keep their names and stay one file each.** `life.tools.appkit.screen` reads
  `tools/ui/static/life-ui.css` and `life-ui.js` by path at import and puts them inside every app
  frame (section 2). `tests/tools/appkit/test_screen.py` checks they are there whole.
- A new part goes into the gallery (`ui.html`) in the same change, and into the list the builder's
  model reads (`assistant/builder/prompts/build_screen.md`, "life의 부품", chapter 42) when app screens
  should use it.
- The layout of life's own pages (shell, tab bar, chat dock, app bar, home grid, and the gallery's
  `.gallery-*` rules) is not the kit: it is in `core/web/static/style.css` (chapter 12).

## 2. How a screen gets the kit

**A page of life** (`core/web/templates/base.html`, which every page extends): `life-ui.css`, then
`style.css`, then the domains' stylesheets (`server.add_stylesheet`); at the end of the body
`life-ui.js`, then `app.js`, then the page's own scripts, all `defer`, so `window.LifeUI` exists when
a page script runs. `app.js` passes two calls on: `Life.toast(message, opts)` and
`Life.confirm(message, opts)` are `LifeUI.toast` and `LifeUI.confirm`; `Life.busy(button, fn, label)`
puts `.is-busy` on the button while `fn` runs. Page scripts use those (ground rules, section 7) and
call `window.LifeUI` directly for the rest (a sheet, a picker, `monthView`).

**An app frame** (`life.tools.appkit.screen.compose`, chapter 22): the frame's CSP lets it load no
file from anywhere (`default-src 'none'`, inline code only), so `compose` inlines one `<style>` with
`life-ui.css` then `frame_base.css`, one `<script>` with `life-ui.js`, then the boot object and
`frame_bridge.js`. `frame_base.css` only makes the app's
colour the accent (the `spec.COLORS` pair, mixed through `--dk` like every token) and keeps the
page see-through. The bridge hands the kit to the screen as `life.ui` (`window.LifeUI`, or `null`
if it failed to load). `LifeUI.today()` is `life.today` there, so a screen and its pickers agree on
the day.

**Theme.** A page follows the phone (`prefers-color-scheme`) unless `<html data-theme="light|dark">`
says otherwise. `base.html` writes the attribute from 설정 → 화면 테마 (`server.theme_of`), and the
routes of the app kit pass the same value to `compose`. Any element with `data-theme` shows that
theme inside it.

**No inline style.** A page of life may not carry `style="…"`, an inline `<style>` or an inline
`<script>` (its CSP is `default-src 'self'`). `life-ui.js` therefore sets style only through the
CSSOM (`el.style`), which the CSP allows, and a part that needs a size or a colour from data takes
it that way (`barChart`'s bars, the slider's `--fill`).

## 3. Tokens

Colours are written once as a light/dark pair: `color-mix(in srgb, DARK var(--dk), LIGHT)`.
`--dk` is `0%` on `:root` and `[data-theme="light"]`, `100%` on `[data-theme="dark"]` and, under
`prefers-color-scheme: dark`, on `:root:not([data-theme="light"])`. `color-scheme` follows. The
tokens are declared on `:root, [data-theme]`, which is why an element with `data-theme` re-declares
them all.

| Group | Tokens |
|---|---|
| Ground and text | `--bg` `--surface` `--surface-2` `--text` `--muted` `--border` `--border-strong` `--sep` |
| Accent | `--accent` (`#2f52c8`, dark `#9db2ff`) `--accent-strong` `--on-accent` `--accent-soft` (the accent at 15%) `--focus` |
| Danger | `--danger` `--on-danger` |
| Tones, each a background and a text colour | `--ok-bg --ok-fg` `--warn-bg --warn-fg` `--danger-bg --danger-fg` `--blue-bg --blue-fg` `--purple-bg --purple-fg` `--gray-bg --gray-fg`; `--ok` and `--warn` are the two `-fg`, kept for older screens |
| Glass | `--card-bg --card-border --card-shadow` (content), `--glass-bg --glass-border --glass-shadow` (what floats; smoked in dark so light text stays readable), `--panel-bg` (the kit's sheets, dialogs and menus), `--sheet-bg` (the sheet of life's own pages in `style.css`), `--input-bg` `--fab-bg --fab-fg` `--scrim` `--toast-bg --toast-fg --toast-action` `--knob` |
| The page | `--edge-top` `--edge-bottom` (the colours that meet the phone's bars) `--wall` (the colour field behind everything) `--blur` (`blur(22px) saturate(1.7)`) |
| Shape and type | `--radius` (22px) `--radius-sm` (14px) `--font` (the system font, then Apple SD Gothic Neo, Noto Sans KR, Malgun Gothic) |

An app's colour:

- `.accent-<name>` (green, teal, blue, indigo, purple, pink, red, orange, amber, gray) sets
  `--app-l` and `--app-d`; `[class*="accent-"]` mixes them into `--app`. The pairs are the ones in
  `life.tools.appkit.spec.COLORS`, so an app's icon in life and its own screen are one colour
  (`tests/tools/ui/test_ui.py` keeps the two in step).
- `.tinted` makes `--app` the accent inside it (`--accent`, `--accent-strong`, `--accent-soft`,
  `--fab-bg`, `--fab-fg`): `<div class="accent-pink tinted">…</div>`. Without `.tinted`, `--app`
  only colours what reads it itself (`progress`, `.ring`).
- In an app frame there is no class: `frame_base.css` sets `--accent` and the rest on
  `:root, [data-theme]`.

Two more are set from outside the token block: `--fill` on an `input[type=range]` (`life-ui.js`
keeps it at the value's share of the track) and `--toast-bottom` (how far above the safe area the
toasts sit; 24px unless the page says more: `style.css` gives the tab bar's height plus 30px, and
84px in chat and app mode).

## 4. Components

Classes and their markup. `[hidden]` always hides (`display: none !important`), because `.btn` and
others set `display`. Buttons, chips, check rows and fields are at least 44px high (`.btn-sm` is
36px, a `.pill` 34px, a piece of `.segmented` or `.subtabs` 40px); fields use 16px text. The gallery
(section 6) shows each of them.

### 4.1 Text

| Class | What |
|---|---|
| `.eyebrow` | the small line above a title (a date, a section) |
| `.title-xl`, `.title` | the big and the plain title |
| `.muted`, `.meta-text` | quieter text; `.meta-text` is also smaller |
| `.hint`, `.note` | a help line under a field; a small note |
| `.big-num` | a large number on its own line |
| `.count` | a small rounded count beside a label (`<span class="count">5</span>`) |
| `.kv` | `<p class="kv"><span>이름</span>값</p>`: a label and its value on one line |
| `.prewrap` | keeps line breaks |
| `.sr-only` | for screen readers only |

### 4.2 Cards and glass

```html
<article class="card">
  <div class="card-head"><h3>제목</h3><span class="meta-text">오른쪽 글</span></div>
  <p class="card-why">한두 줄 설명</p>
  <div class="actions"><button class="btn btn-primary">확인</button><button class="btn btn-quiet">나중에</button></div>
  <a class="card-link" href="…"><span>더 보기</span><span aria-hidden="true">›</span></a>
</article>
```

- `.card`: frosted content (`--card-bg`, blur). A card inside a card is flat (`--surface-2`).
  `.card-title` is a title line in a card without a head.
- `.glass`: the brighter panel for what floats. `.glass-btn`: a round 44px glass button (an `a` or a
  `button` with an svg). `.glass-pill`: a glass pill with `.logo-dot` (a round mark) and `.pill-text`
  (cut with an ellipsis).
- `backdrop-filter` makes a containing block: nothing `position: fixed` goes inside a card, a glass
  panel, a sheet or a notice.

### 4.3 Badges, pills, chips, tags

| Markup | What |
|---|---|
| `<span class="badge badge-ok">완료</span>` | a state. Tones: none (gray), `-ok` (= `-green`), `-warn`, `-danger`, `-blue`, `-purple`, `-gray`, `-accent` |
| `<div class="pills"><a class="pill pill-warn" href="…">할 일 3</a>…</div>` | counts that link somewhere. Tones: none, `-warn`, `-ok`, `-blue`, `-accent` |
| `<div class="chips"><button class="chip" aria-pressed="true">전체</button>…</div>` | choices to press. Pressed is `aria-pressed="true"` or `.is-on`; the page's script moves it |
| `<label class="pick"><input type="checkbox"><span>글</span></label>` | a chip that is a real check box or radio (the input is hidden, the span is drawn) |
| `<div class="tags"><span class="tag">#청년</span>…</div>` | labels, not pressed |

### 4.4 Notices, empty states, loading

| Class | What |
|---|---|
| `.notice` | something to know (blue). `.notice-ok` (green), `.notice-danger` (red); `a.notice.notice-link` makes the whole notice a link |
| `.banner` | something to do (orange) |
| `.error-box` | a red box for an error in the page; `.error-text` a red line |
| `.error` | the error line of a form: `<p class="error" role="alert" data-error hidden></p>`, filled by `Life.showError` |
| `.status` | a quiet status line that keeps its height when empty (`role="status"`) |
| `.empty` | nothing here yet: `<div class="empty"><div class="empty-icon">🗒️</div><h3>…</h3><p>…</p><div class="actions">…</div></div>` |
| `.waiting` | a line with a spinner before it; `.spinner` is the spinner alone |
| `.skeleton` | a shimmering placeholder: `.skeleton-title`, `.skeleton-line`, `.skeleton-line.short` |

### 4.5 Buttons

| Class | What |
|---|---|
| `.btn` | the plain button (an `a` or a `button`). `.btn-primary` (the accent), `.btn-quiet` (no ground), `.btn-danger`, `.btn-glass`; sizes `.btn-sm`, `.btn-block` (full width); `disabled` dims it |
| `.is-busy` | on a `.btn` or `.icon-btn` while a request runs: a spinner before the label (`Life.busy` sets it) |
| `.icon-btn` | a round 44px button with an svg, on `--fab-bg` (the accent); `.icon-btn.quiet` is gray |
| `.fab` | the round + button fixed at the bottom right (`--fab-bg`, the app's colour in a frame or under `.tinted`) |
| `.actions` | a row of buttons that wraps |

### 4.6 Fields

```html
<div class="field"><label class="label" for="money">금액 <span class="unit">(원)</span></label>
  <input type="text" id="money" inputmode="numeric" placeholder="0"></div>
<fieldset class="field"><legend>하나 고르기</legend>
  <div class="checks"><label class="check"><input type="radio" name="pay" checked><span>현금</span></label>…</div></fieldset>
<div class="segmented"><label><input type="radio" name="view" checked><span>할 일</span></label>…</div>
<label class="set-row">…<input type="checkbox" class="switch" checked></label>
```

- `.field` holds a `.label` (or a `legend` in a `fieldset`), the control and a `.hint` or `.error`.
  `.unit` is the lighter unit in a label.
- Text-like inputs (`text number password email tel url search date month time datetime-local` and
  no type), `select` and `textarea` are styled by tag, with no class.
- Check boxes and radios are drawn by life. `.check` is a pressable row around one, `.checks` a
  wrapping group of them.
- A switch is `<input type="checkbox" class="switch">` (or `role="switch"`).
- `.segmented`: radios in labels, shown as one control; the checked one is the glass piece.
- `input[type=range]` is a slider whose filled part follows `--fill`.
- `input[type=date|month|time]` and `select` become life's pickers, and
  `input[type=number][data-stepper]` gets − and + (`LifeUI.enhance`, section 5.4). The classes it adds:
  `.lu-native` (the native field, kept and hidden), `.lu-pick` (the button in its place;
  `.lu-pick-text`, `.is-empty` while it shows the placeholder), `.lu-stepper`.
- `.lu-search`: `<div class="lu-search"><svg…/><input type="search"></div>`, a search box with the
  magnifier inside.

### 4.7 Lists and rows

```html
<ul class="list"><li class="list-row"><a href="…"><span class="list-main">제목</span><span class="list-sub">아랫줄</span></a></li></ul>

<ul class="rows"><li class="drow"><a href="…">           <!-- or <div class="drow-body"> when it is not a link -->
  <span class="dchip due-soon">D-2</span>
  <span class="drow-text"><span class="drow-main">드레스 피팅</span><span class="drow-sub">💍 결혼 준비 · 12월 10일 (수)</span></span>
  <span class="drow-end badge badge-warn">곧</span></a></li></ul>

<label class="set-row"><span class="set-row-icon">🔔</span>
  <span class="set-row-text"><span class="set-row-main">아침 알림</span><span class="set-row-sub">설명</span></span>
  <input type="checkbox" class="switch"></label>
```

- `.list > .list-row`: plain rows; the row's body is an `a` or `.list-body`.
- `.rows > .drow`: a row with a date. `.dchip` is the D-day chip: `.due-soon` orange, `.due-late`
  red, `.is-done` green (`LifeUI.dday` gives the label and the class). `.drow-end` is what sits at
  the right.
- `.set-row`: what it is on the left, its control on the right (a `label` around a switch, or an `a`).
- `.due` is a due line in text: `.due-near` orange, `.due-soon` red, `.due-past` struck through.
- `.plain` and `.todo`: lists with an accent dot. `.timeline`: `<ul class="timeline"><li><span
  class="timeline-date">11월 2일</span><p class="timeline-head"><strong>계약</strong></p>…</li></ul>`,
  dots on a line.

### 4.8 Folds, menus, tabs

- `<details class="fold"><summary>자세히</summary>…</details>`: a link-like line that opens text.
- `<details class="accordion"><summary>제목</summary><div class="accordion-body">…</div></details>`:
  a card that opens, with + and −.
- `<details class="menu"><summary>…</summary><div class="menu-sheet"><a class="menu-item">…</a><button
  class="menu-item menu-danger">…</button><p class="menu-note">…</p></div></details>`: a menu that drops
  from a button.
- `<div class="subtabs" role="tablist"><button class="subtab is-active" role="tab"
  aria-selected="true">할 일 <span class="count">5</span></button>…</div>`: tabs inside a screen (links
  or buttons). Active is `.is-active` or `aria-selected="true"`. The row scrolls sideways when it
  does not fit.

### 4.9 Numbers

| Markup | What |
|---|---|
| `<nav class="stat-tiles"><a class="stat stat-warn" href="…"><strong>6</strong><span>확인할 혜택</span></a>…</nav>` | three glass tiles in a row. Tones of the number: `-warn`, `-ok`, `-blue`, `-accent` |
| `<div class="widgets"><a class="widget" href="…"><span class="widget-icon">💍</span><span><span class="widget-num">D-24</span><span class="widget-label">결혼식</span><span class="widget-sub">1월 1일 (목)</span></span></a>…</div>` | two tall cards in a row |
| `<p class="progress-line"><progress value="8" max="13">8/13</progress>완료 8/13</p>` | a thin bar and its text; `progress` alone works too. The bar is `--app` when there is one, else the accent |
| `.ring` | a ring with a percentage: made by `LifeUI.ring(pct)` (`.ring-track`, `.ring-fill`, `.ring-pct`) |
| `.lu-bars` | a bar chart: made by `LifeUI.barChart` (`.lu-bar`, `.lu-bar-track`, `.lu-bar-fill`, `.lu-bar-value`, `.lu-bar-label`) |

### 4.10 What `life-ui.js` draws

These classes belong to parts the script makes; markup written by hand does not use them.

| Part | Classes |
|---|---|
| Month calendar (`pickDate`, `monthView`) | `.lu-month` (`.lu-monthview`), `.lu-cal-nav` (`.lu-cal-arrow`, `.lu-cal-title`), `.lu-cal-grid`, `.lu-cal-wd`, `.lu-cal-day` (`.is-sun` red, `.is-sat` blue, `.is-today` ringed, `.is-selected`; a day outside `min`..`max` is `disabled`), `.lu-mark` (the dot of a marked day); years and months as `.lu-years`, `.lu-cells` (`.four`) of `.lu-cell` |
| Time (`pickTime`) | `.lu-time` with two `.lu-time-col` of `.lu-time-item` and `.lu-time-sep` |
| Options (`pickOption`) | `.lu-options` of `.lu-option` (`.lu-option-text`, `.lu-option-check`), `.lu-group`, `.lu-none`, the `.lu-search` box |
| Layers | `.lu-backdrop`; `.lu-sheet` (`.lu-sheet-handle`, `.lu-sheet-head`, `.lu-sheet-title`, `.lu-close`, `.lu-sheet-body`, `.lu-sheet-foot`); `.lu-dialog` (`.lu-dialog-title`, `.lu-dialog-text`, `.lu-dialog-actions`); `.lu-toasts` of `.lu-toast` (`.has-action`, `.lu-toast-action`, `.is-leaving`); `.is-open` while shown; `html.lu-locked` while a layer is open |

### 4.11 Motion

Presses move instead of jumping: `.btn .icon-btn .chip .subtab .fab .pill .widget .card-link`
shrink to 0.96 while pressed, `.list-row > a` and `.drow > a` dim. A panel that appears fades up:
`[role="tabpanel"]`, `.tab-panel` and `[data-panel]` when not `[hidden]`, and what an opened
`details.accordion` or `details.fold` shows. So a tab switch written by the model is smooth when its
panels use one of those. All of it is off under `prefers-reduced-motion`.

## 5. `window.LifeUI`

Loaded once (`if (window.LifeUI) return`). Dates are ISO strings: `2026-12-08`, `2026-12`, `15:30`.

### 5.1 Dates

| Call | Gives |
|---|---|
| `today()` | `"YYYY-MM-DD"`: `life.today` in a frame, else the device's date |
| `formatDate(date, {short})` | `"2026년 12월 8일 (화)"`; `short` leaves this year's year out |
| `formatMonth(month)` | `"2026년 12월"` |
| `formatTime(time)` | `"오전 11:00"` |
| `daysUntil(date)` | days from today (negative when past), `null` for no date |
| `dday(date)` | `{days, label, className}`: label `오늘`, `내일`, `D-5`, `3일 지남`; className `due-late` when past, `due-soon` within 3 days, else `""` (for `.dchip`) |

### 5.2 Layers

- `sheet({title, body, actions, initialFocus, onClose})` → `{el, body, foot, close(value), closed}`.
  A bottom sheet. `body` is a node, or a text (it becomes a paragraph). `actions` is
  `[{label, kind, value, onClick(api)}]`: buttons in the foot (`kind` is a button class such as
  `"btn-primary"`; without actions there is no foot and `foot` is `null`); pressing one closes the
  sheet with its `value`, unless its `onClick` returns `false` (it then closes itself with
  `api.close(value)`, or stays open to show an error). `closed` is a Promise of the value, `null`
  when the sheet was dismissed; `onClose(value)` gets the same. `initialFocus` is the element that
  takes the focus (else the first thing that can).
- `confirm(message, {title, ok, cancel, danger})` → Promise of `true` (ok) or `false`. A dialog in
  the middle; `ok` and `cancel` are the labels (확인, 취소), `cancel: false` leaves the button out,
  `danger` makes ok red and puts the focus on cancel. Line breaks in the message are kept. It stands
  in for `window.confirm`, which is blocked in a frame.
- `alert(message, {title, ok})` → Promise, resolved when closed. A `confirm` without cancel.
- `toast(message, {action, onAction, duration})` → `{close}`. At most 3 at once; it leaves after
  3.5 seconds, 6 with an action (a label that calls `onAction`, as in 되돌리기).
- `closeLayers()` → Promise. Closes every open sheet and dialog, the top one first, each as if it
  had been closed without an answer (a `confirm` answers `false`, a sheet or a picker `null`), and
  resolves when all are gone and the history entries they pushed are stepped back; a layer that is
  already on its way out is waited for. With none open it resolves at once. It is for the shell,
  which calls it before it swaps to another page (a history step still to come would undo the one
  the shell adds); a page or an app screen has no use for it. Toasts are not layers and stay.

Sheets and dialogs share one stack. The backdrop closes the top layer on a tap, Escape closes it,
Tab stays inside it, the focus moves in and goes back to where it was, and the page behind does not
scroll (`html.lu-locked`). Outside a frame every layer pushes a history entry, so the phone's back
button closes the layer instead of leaving the page; closing it in the page steps that entry back
first and resolves after the `popstate` (or 600 ms), so a handler that navigates right after never
races the history step.

### 5.3 Pickers

Each opens a sheet and returns a Promise of the chosen value, `""` when 지우기 was pressed, or `null`
when the sheet was closed without choosing.

| Call | Notes |
|---|---|
| `pickDate({value, min, max, title, marks, clearable})` | a month grid with today ringed, Sunday red, Saturday blue; the title opens years, then months; `marks` is `{date: true or "what"}` (a dot, and the text for screen readers); buttons 지우기 (`clearable`) and 오늘 (when today is within `min`..`max`) |
| `pickMonth({value, min, max, title, clearable})` | twelve months of a year, the title opens years; 이번 달 |
| `pickTime({value, step, title, clearable})` | hours and minutes as two columns to tap; minutes by `step` (seconds, like the input's attribute; 5 minutes without one); 확인 |
| `pickOption({options, value, multiple, title, search})` | `options` is `[{value, label, disabled, group}]`; a search box when `search` is set or there are more than 8; `multiple` takes and gives an array and closes with 완료. Values are strings |

### 5.4 Native fields: `enhance(root)`

Runs on the whole page at load and, through a MutationObserver on `body`, on anything added later (a
sheet's form, a screen drawn again). A page calls it only for nodes it has not put in the document yet.

- `input[type=date]`, `[type=month]`, `[type=time]` and `select` (single and `multiple`): a `.lu-pick`
  button is put after the field, which stays in the form as `.lu-native` (hidden, `tabindex=-1`,
  `aria-hidden`). The button shows the value in Korean ("2026년 12월 24일 (목)", "2027년 5월",
  "오전 11:00", the option's text) or the placeholder (`placeholder`, `data-placeholder`), takes its
  name from the field's labels, and opens the picker (so does a click on a label that is not around
  the button). The picker's title is the label's text (or `data-title`); 지우기 is there unless the
  field is `required`; `min`, `max` and `step` are the field's.
- The field keeps working for code: a chosen value is set with the prototype's setter and fires
  `input` and `change` when it changed; the field's own `value` setter (and a select's
  `selectedIndex`) is wrapped and `showPicker()` replaced, and `change`, `input`, the form's `reset`
  and a MutationObserver on the field keep the button in step. So code that reads or sets `.value`
  needs no change.
- `input[type=range]` gets `--fill`. `input[type=number][data-stepper]` is wrapped in `.lu-stepper`
  with − and + (`stepDown`/`stepUp`, firing `input` and `change`).
- `data-native` on a field, or on anything around it, keeps the browser's own control.

### 5.5 Showing things

- `barChart(target, data, {max, format, height, label})` → the `.lu-bars` element, put into `target`
  in place of what was there (`target` may be `null`). `data` is `[{label, value, color}]`; `format(value)`
  writes the number over each bar; `label` is what a screen reader hears.
- `ring(pct, {text, label})` → a `<span class="ring">` to put anywhere; `text` replaces "62%" inside.
- `monthView(target, {month, marks, selected, min, max, onSelect, onMonth})` → `{el, month(),
  setMonth(month), setMarks(marks), select(date)}`. A month calendar that stays on the page: arrows
  move a month (`onMonth("YYYY-MM")`), the title goes back to this month, a day pressed is selected
  (`onSelect(date)`), arrow keys move between days.
- `icon(name, size)` → an svg element: `down left right calendar clock close check search minus plus`.

## 6. The gallery: `/settings/ui`

`GET /settings/ui` (`routes.ui_gallery`, any logged-in member) renders `ui.html` under the 설정 tab
with `colors`, the names of `spec.COLORS`. 설정 → life 정보 links to it. It is where a part is looked
at before it is used, and where a change to the kit is checked in both themes.

- Groups, each a `section.gallery-group`: 앱 색 (a `.tinted` primary button per colour); 글자; 버튼;
  뱃지, 알약, 칩, 태그; 카드와 알림; 목록; 숫자; 입력; 탭; 달력; 시트, 확인, 토스트, 고르기; 비었을 때,
  불러올 때, 접기.
- At the top a `.segmented` 지금 테마 / 밝게 / 어둡게 (`[data-gallery-theme]`, radios `preview_theme`)
  previews a theme on this page only: it sets `data-theme` on `<html>` and saves nothing. The saved
  choice is 설정 → 화면 테마.
- `static/gallery.js` is `Life.page("ui", {mount, unmount, update, live: false})`. `mount(root)`
  finds the samples under `root` by `data-demo="<name>"` and makes them move: `busy` (a button that
  waits 1.5 s through `Life.busy`), `chips`, `subtabs`, the ring (`[data-demo-ring="62"]` is
  replaced by `LifeUI.ring`), `bars` (`barChart`), `#ui-range` with `range-out`, `month` with
  `month-out` (`monthView` with four marked days of this month), and the buttons `sheet`, `confirm`,
  `confirm-danger`, `alert`, `close-layers` (겹친 창 함께 닫기: an alert over a sheet, closed
  together by `closeLayers()` after 1.5 s), `toast`, `toast-action`, `pick-date`, `pick-month`,
  `pick-time`, `pick-option` (`pick-out` shows what a dialog or a picker answered, and that the two
  layers were closed). `unmount()` takes every listener away, lets a waiting button go, and puts
  back the theme the page came with (and the switch on 지금 테마), so a preview never follows the
  member to another page. A sheet, dialog or toast a sample opened is the kit's own and closes as
  everywhere.
- Nothing on the page is the member's data, and what it shows is what the member did to the samples,
  so the page is not live (`live: false`: the shell does not refresh it by itself). When the page is
  changed in place all the same (`Life.refresh()`), `update(root)` looks whether every element the
  showing listens on, writes to or drew (the ring, the bars, the calendar) is still on the page, and
  that no ring's place came back empty. If so it does nothing, and the samples stay as the member
  left them; if not, the showing ends as in `unmount` (the preview too) and starts again on what is
  there now.
- The script makes no request and saves nothing.

## 7. Tests

- `tests/tools/ui/test_ui.py`: the kit still offers the names screens use (the functions of
  `LifeUI`, a sample of the classes); every colour of `spec.COLORS` has its `.accent-<name>` class
  with the same pair, in the same order; the gallery is a page named `ui`, for members only, with
  every colour; every `data-demo` the script looks for is on the page; the script is one
  `Life.page("ui")` with `update` and `live: false` that does not reload, navigate, fetch or listen
  on `window` or `document`; `closeLayers` goes through the layers' own closing.
- `tests/assistant/chat/test_chat_apps_web.py`: every page loads the kit before its own files; the
  gallery shows its parts. `tests/web/test_pages.py`: the kit's files are served as static files.
  `tests/tools/appkit/test_screen.py`: the two files are inside an app frame, whole.
- A script's behaviour is not run by the suite (there is no browser in it): after changing
  `life-ui.js` or `gallery.js`, run `node --check` on the file and open `/settings/ui` on a scratch
  server in both themes.
