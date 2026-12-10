# 리팩토링: 목표 구조와 진행 방법

상태: **사용자 승인, 진행 중** (2026-12-10). 기준 문서는 [PRODUCT.md](PRODUCT.md)의 "대전제"와 9장 "정한 것"이다.
기준점 커밋: `6808e11` (리팩토링 전 전체).

## 0. 목표와 지킬 것

**목표**: 코드·화면·문서를 대전제의 구획에 1:1로 맞춘다. 한 가지 일을 하려면 그 구획 폴더와 그 챕터 문서만 읽으면 되게.

| 층 | 구획 | 뜻 | 폴더 |
|---|---|---|---|
| 4 (맨 위) | 비서(마스터) | 브리핑(고정 알림), 채팅(요청·제안·물어보기), 앱 빌더, 프로필·가족·설정 **화면과 대화**, 보고 양식 템플릿 | `life/assistant/` |
| 3 | 일(앱) | 정부 혜택, 주식칼럼 — 같은 깊이, 같은 모양 | `life/apps/` |
| 2 | 비서의 도구 | UI 부품 모음, 서버 코드 도구 모음, 앱 규격(설계도·기록·화면 틀·코드 실행·자동 작업·계정) | `life/tools/` |
| 1 (바닥) | 바탕 | 모두가 쓰는 것: 설정, DB 연결, AI 호출, 웹 서버 껍데기, 로그인, 푸시, **프로필·구성원 데이터**, 등록부·기능 목록·보고 계약·이벤트 | `life/core/` |

채팅으로 만든 앱의 코드는 지금처럼 저장소가 아니라 `~/.life/apps/<id>/`에 있다. 모양(설계도·화면·`app.py`·기록)은 기본 앱과 같다.

### 0.1 층과 방향 (2026-12-10 더함, 사용자 승인)

이름 주의: 사용자가 말한 "모든 앱을 참조하는 코어"는 여기서 **비서(`assistant`)** 다. 폴더 `core`는 그 반대로 맨 아래 **바닥**이다.

```
assistant (비서)   ← 모든 앱을 본다. 단, 등록부로만
   ↓
apps (일들)        ← 서로 모른다
   ↓
tools (도구)       ← 앱과 비서가 쓴다
   ↓
core (바닥)        ← 위를 하나도 모른다. 모두가 쓴다
```

- **import는 아래 방향으로만.** 앱끼리는 서로 import하지 않는다. `core`는 위 층을 import하지 않는다.
- **비서도 앱 속을 직접 뒤지지 않는다.** 앱은 시작할 때 `core/registry`에 창구 셋을 **등록**하고, 비서는 등록부만 본다.
  - `report`: 보고 데이터(3장)
  - `actions`: 할 수 있는 일(3.1)
  - `answer_context`: 물어보기에 답할 거리
  - 새 앱을 붙일 때 비서 코드를 고치지 않는다. 기본 앱과 채팅으로 만든 앱(appkit이 대신 등록)이 같은 등록부에 들어간다.
  - 앱이 다른 앱을 들여다보던 것(앱 메뉴의 "관련 혜택")은 비서가 두 앱의 창구를 엮어 보여 준다.
- **모두가 쓰는 데이터는 바닥에.** 프로필 값과 구성원의 읽기·쓰기는 `core/profile`, `core/family`. 그것을 채우는 화면과 대화
  (프로필 화면, 채팅으로 채우기, 초대 화면)는 비서. 앱은 바닥에서 읽기만 한다.
- **구획 사이 알림은 이벤트로.** `core/events`: "프로필이 바뀜" → 혜택이 자기 질문을 닫음, "기록이 바뀜" → 열린 화면 갱신(SSE, 5장).
  아래 층이 위 층을 부르지 않고도 알릴 수 있다.
- **조립은 한 곳.** `life/boot.py`(와 `cli.py`)만 모든 구획을 불러 등록하고 웹 앱을 만든다. 방향 규칙의 유일한 예외다.
- **시험이 지킨다.** `tests/test_layers.py`가 모든 파일의 import를 읽어 방향을 검사한다. 뼈대 단계에서 남은 위반은 그 시험의
  "남은 것" 목록에 이유와 함께 적고, 1~2단계에서 0으로 만든다. 새 위반은 시험이 막는다.
- 데이터 권한은 따로다: 만든 앱의 서버 코드는 도구 모음(`ctx`)으로 자기 기록만, "나만" 앱·계정 값 검사는 기능 함수 안에서 한 번.

**지킬 것**
- **동작은 그대로.** 바뀌는 것은 아래 셋뿐이다.
  1. SPA처럼 부드러운 화면(5장, 사용자 결정).
  2. 비서 제안에서 "안 본 혜택"과 "앱 챙기기"를 뺀다(PRODUCT 9장 9). 혜택은 브리핑 탭, 앱 진행도 브리핑 탭.
  3. 보고 양식 통일: 홈·브리핑의 앱별 카드가 같은 템플릿을 쓴다(겉모습은 지금과 거의 같게).
  4. 모든 기능을 채팅으로도(3.1 기능 목록). 지금 채팅이 못 하는 기능(앱 공유 바꾸기, 날짜 알림 끄기, 보관·되살리기,
     완전히 지우기, 자동 작업 지금 실행, 혜택 상태 바꾸기, 설정 바꾸기 등)이 채팅으로도 된다.
  5. 앱 완전히 지우기를 앱 메뉴(만든 사람만)와 채팅에 둔다(PRODUCT 9장 10).
- **주소는 그대로.** 페이지·API 주소를 하나도 바꾸지 않는다(설치된 PWA, 푸시 링크, 북마크가 깨지지 않게).
- **DB는 그대로.** 파일 셋(정책·가족·구성원)과 테이블, 버전을 바꾸지 않는다. 코드에서 테이블을 다루는 파일만 구획별로 나눈다.
- **명령과 예약 작업은 그대로.** `life serve`, `life daily …`, `scripts\*.ps1`, "Life Server" 작업.
- **프롬프트 글은 그대로**(파일 자리만 옮김). 모델 호출 결과가 달라지지 않게.
- 단계마다 전체 시험 통과 + 커밋. 실서버 배포는 마지막에 한 번.

## 1. 목표 폴더 지도

```
src/life/
  boot.py, cli.py, __main__.py   조립: 구획을 불러 등록하고 웹 앱·명령을 만든다 (방향 규칙의 예외)
  core/                       바탕 (맨 아래)
    config.py
    db/        conn.py(연결·스키마·마이그레이션), schema_*.sql, kv.py(설정 값), util.py
    llm/       provider.py(프롬프트를 이름으로 찾기 포함), codex_cli.py, claude_api.py, fake.py, cancel.py, usage.py
    web/       server.py(미들웨어, render, 정적 파일·템플릿 찾기, 오류 화면), deps.py, fmt.py
               templates/ base.html, _macros.html, error.html, login.html, join.html, setup.html
               static/   shell.js(화면 전환·새로 받기·실시간), 공통 CSS, sw.js, manifest, icons
    auth.py    로그인·세션          push.py   웹 푸시 보내기와 구독
    family.py  구성원·초대 데이터    profile/  칸 사전(fields), 조건 계산(eval), 저장(repo)
    evidence.py 인용 확인           http.py   예의 바른 HTTP
    registry.py 앱 등록부           actions.py 기능 목록(화면·채팅 공용)
    report.py  보고 데이터 모양     events.py  구획 사이 알림 + SSE
  tools/                      비서의 도구
    ui/        life-ui.css, life-ui.js, UI 모음 화면
    toolkit/   서버 코드 도구 모음 + toolkit.md
    appkit/    앱 규격: spec, records, screen(틀·검사·bridge), runner, jobs, code(코드·계정), project(진행),
               basic(기본 화면), finish(마무리), report(만든 앱의 보고 데이터), repo, routes, templates, static
  apps/                       일 (같은 깊이)
    benefits/  정부 혜택
      collect/   수집·파싱·정부24
      pipeline/  gate, extract, upsert, lifecycle, catalog, triage, match, classify, point, arrange, brief, daily
      repo/      policy(정책 DB), member(판정·질문·상태·브리핑), runs(실행 기록), marks(서로의 표시)
      report.py, actions.py, routes.py, templates/, static/, prompts/, cli.py
    stocks/    주식칼럼
      gant.py, trend.py, repo.py, report.py, actions.py, routes.py, templates/, static/, prompts/
  assistant/                  비서 = 마스터 (맨 위)
    briefing/  고정 알림: 홈, 브리핑 탭, 아침 푸시, 다가오는 일, 주간 진행
    chat/      요청 창구: 대화 처리, 후보·적용, 파일 붙이기, 기록 찾기, 물어보기(ask), 채팅 화면
    suggest/   제안: 먼저 말 걸기, 관심사
    builder/   앱 빌더: 묻기·기획서·코드 짜기·시험 실행·화면 짜기
    report/    보고 양식 템플릿(타일·다가오는 일 줄·알림 카드·진행 카드·푸시 줄)
    profile/   프로필 화면      family/  초대·구성원 화면      settings/  설정 화면, 테마, 첫 화면
```

### 1.1 모든 구획이 따르는 같은 모양

```
<구획>/
  __init__.py    한 줄: 이게 뭔지, 챕터 문서 경로
  *.py           일 (파일 하나 400줄 안팎을 넘으면 나눈다)
  repo.py        이 구획의 테이블만
  routes.py      FastAPI 라우터(페이지 + API). 주소는 지금 그대로
  templates/     이 구획의 화면
  static/        이 구획의 JS·CSS (페이지 JS는 5장 규칙)
  prompts/       이 구획의 프롬프트 .md + 스키마 .json
  report.py      (앱만) 비서에게 내는 보고 데이터
```

- 프롬프트는 이름으로 찾는다: `render_prompt("chat")`이 `life/**/prompts/chat.md`를 찾는다. 이름이 겹치면 시작할 때 오류.
- 템플릿·정적 파일도 구획 폴더에서 찾는다(Jinja 로더가 구획 폴더들을 함께 본다, 정적 파일은 `/static/<구획>/…`).
  정적 파일 주소도 그대로다(`/static/chat.js`). 서버가 파일 이름으로 구획 폴더들에서 찾는다(이름이 겹치면 시작할 때 오류).

## 2. 지금 → 목표 (파일 옮김표)

| 지금 | 목표 |
|---|---|
| `config.py`, `cli.py` | `core/` |
| `db/conn.py`, `db/schema_*.sql` | `core/db/` |
| `db/me_repo.py` (906줄) | 나눔: 프로필·질문→`assistant/profile/repo.py`(질문은 ❓ 혜택), 판정·간단 검토·항목 상태·브리핑·POINT·실행 기록→`apps/benefits/repo.py`, 물어보기·채팅→`assistant/chat/repo.py`, 앱·기록·자동 작업→`tools/appkit/repo.py`, 푸시 구독→`core/push.py`, kv→`core/db/kv.py` |
| `db/policy_repo.py` | `apps/benefits/repo.py` (정책 DB 쪽) |
| `db/family_repo.py` | `assistant/family/repo.py` |
| `llm/*` | `core/llm/` (프롬프트·스키마는 각 구획 `prompts/`로) |
| `web/app.py` (2,299줄, 경로 89개) | `core/web/server.py`(껍데기) + 구획마다 `routes.py` |
| `web/auth.py`, `web/push.py`, `web/fmt.py`, `web/cli.py` | `core/` |
| `pipeline/evidence.py` | `core/evidence.py` |
| `collect/http.py` | `core/http.py` |
| `profile/*` | `assistant/profile/` |
| `pipeline/chat.py` (1,122줄) | 나눔: `assistant/chat/`(대화·후보·적용·작업 스레드), `assistant/builder/`(묻기·기획서·코드·화면), 마무리→`tools/appkit/finish.py`(앱 규격의 기능, 채팅은 기능 목록으로 부름) |
| `pipeline/attach.py`, `lookup.py`, `ask.py` | `assistant/chat/` |
| `pipeline/nudge.py` | `assistant/suggest/` ("안 본 혜택" 종류는 빼고 브리핑으로) |
| `pipeline/remind.py` | `assistant/briefing/` |
| `pipeline/brief.py`, `arrange.py` | `apps/benefits/pipeline/` (혜택 브리핑 데이터) |
| 나머지 `pipeline/*` (gate, extract, upsert, lifecycle, catalog, triage, match, classify, point, daily, cli) | `apps/benefits/pipeline/` |
| `collect/*` | `apps/benefits/collect/` |
| `stocks/*` | `apps/stocks/` |
| `apps/*` (spec, store, screen, runner, jobs, code, project, views, frame_*) | `tools/appkit/` |
| `toolkit/*` | `tools/toolkit/` |
| `web/static/life-ui.*`, `templates/ui.html`, `gallery.js` | `tools/ui/` |
| `web/static/style.css` (699줄) | 나눔: 공통 레이아웃·탭바·앱바→`core/web/static/shell.css`, 화면별→각 구획 `static/` |
| `templates/home.html`, `briefing.html`, `sysapp.html` | `assistant/briefing/templates/` |
| `templates/chat.html`, `ask.html` + `chat.js`, `ask.js` | `assistant/chat/` |
| `templates/settings.html`, `profile.html` + JS | `assistant/settings/`, `assistant/profile/` |
| `templates/app*.html`, `_appbar.html` + `apps.js`, `appframe.js` | `tools/appkit/` |
| `templates/benefits.html`, `item.html`, `wallet.html`, `questions.html`, `filtered.html` + JS | `apps/benefits/` |
| `templates/stocks_*.html`, `_stocks.html` + `stocks.js` | `apps/stocks/` |
| `tests/…` | 구획과 같은 모양으로 (`tests/core`, `tests/assistant/chat`, `tests/apps/benefits` …) |

## 3. 보고 양식 (새로: 데이터 모양은 `core/report.py`, 그리는 템플릿은 `assistant/report/`)

비서가 일마다 다른 보고서를 받지 않는다. 각 앱은 **정해진 모양의 데이터**만 내고, 화면과 푸시 모양은 비서의 템플릿이 그린다.

```python
# 앱이 내는 것 (apps/<x>/report.py 또는 만든 앱은 tools/appkit/report.py가 대신)
def report(ctx) -> Report: ...

Report(
  app      = {key, name, icon, color, url},
  tiles    = [Tile(label, value, url)],                  # 요약 숫자 (홈 위젯, 앱 머리 타일)
  coming   = [Coming(date, title, url, done=False)],     # 다가오는 일 (홈·브리핑, 아침 푸시 줄)
  notices  = [Notice(kind, title, body, url, due, level)],# 고정 알림 (받을 수 있는 혜택, 기한, 끝나 가는 것)
  progress = Progress(done, total, next) | None,          # 진행 (홈 링, 주간 진행 알림)
  ideas    = [Idea(topic, title, body, facts, score, say|url)], # 제안 후보 (비서 제안이 고름)
  context  = str,                                         # 채팅에 줄 요약 (최근 기록·합계)
)
```

- 템플릿(`assistant/report/templates/`): 타일, 다가오는 일 줄, 알림 카드, 진행 카드, 푸시 줄. 브리핑 탭·홈·아침 푸시·주간 알림이 모두 이것을 쓴다.
- 정부 혜택: tiles = 확인할 혜택·쓰는 혜택·질문, coming = 신청 기한, notices = 1등급 새 혜택·바뀜·끝나 가는 내 혜택.
- 주식칼럼: tiles = 오늘 컬럼·찾아본 종목, notices = 동향 정리 끝남.
- 만든 앱: appkit이 설계도에서 읽어 만든다(지금 `project.py`가 하는 일: 마감 날짜 칸 → coming, 완료 칸 → progress).
- 물어보기: 채팅이 묻고, 정부 혜택은 `answer_context(question)`(관련 항목과 원문)를 낸다. 다른 앱도 같은 이름으로 낼 수 있다.

### 3.1 기능 목록 (모든 기능은 채팅으로도)

화면 버튼과 채팅이 **같은 함수**를 부르게, 구획마다 `actions.py`에 할 수 있는 일을 등록한다.

```python
@action("app.finish", label="앱 마무리", confirm="card", owner_only=False)
def finish_app(ctx, app_id: int) -> Result: ...

@action("app.purge", label="앱 완전히 지우기", confirm="type_name", owner_only=True)
def purge_app(ctx, app_id: int) -> Result: ...
```

- 등록된 기능은 (1) 그 구획의 API 경로가 부르고 (2) 채팅 프롬프트에 "할 수 있는 일" 목록으로 들어가며, 채팅 답이
  "이 기능을 이 인자로"라고 고르면 **후보 카드**가 되어 사용자가 적용해야 실행된다(원칙 2: 조용히 바꾸지 않음).
- `confirm`: `none`(읽기, 열기), `card`(후보 카드의 적용), `type_name`(이름을 그대로 적어야 함: 완전히 지우기).
- 권한(`owner_only`, 관리자 전용)은 함수 안에서 한 번만 검사한다. 화면이든 채팅이든 같다.
- 시험: 기능마다 "화면 API로 부르기"와 "채팅 후보로 적용하기"가 같은 결과인지 하나씩.
- **예외 하나: 비밀 값.** 앱 계정(아이디·비밀번호)과 로그인 비밀번호는 채팅·AI를 거치지 않는다. 채팅은 "계정 넣기" 시트를
  여는 링크만 준다. 기능 목록에 `secret=True`로 표시한다.

## 4. 문서

- `docs/PRODUCT.md`: 기능과 기획(무엇을). 사용자와 같이 고친다.
- `docs/IMPLEMENTATION.md`: **목차만.** 챕터 번호, 제목, 한 줄 설명, 파일 경로.
- `docs/impl/<번호>-<구획>.md`: 챕터마다 한 파일. 코드 구획과 1:1.
  ```
  docs/impl/
    00-ground-rules.md     원칙, 구획 모양, 이름 규칙, 배포 순서
    10-core-config-db.md   20-core-llm.md   30-core-web-shell.md (화면 전환·실시간 포함)
    40-assistant-family-profile.md  41-assistant-report.md  42-assistant-briefing.md
    43-assistant-chat.md  44-assistant-suggest.md  45-assistant-builder.md  46-assistant-settings.md
    50-tools-ui.md  51-tools-toolkit.md  52-tools-appkit.md
    60-apps-benefits-collect.md  61-apps-benefits-pipeline.md  62-apps-benefits-screens.md
    70-apps-stocks.md
  ```
- `docs/DESIGN.md`(결정의 이유와 역사)는 그대로 두고, 맨 위에 PRODUCT·impl 목차 링크만 단다. `APP_CONTAINER.md`는 비서 빌더·appkit 챕터로 흡수하고 남은 계획은 PRODUCT 8장으로.
- 저장소 맨 위 `CLAUDE.md`(새로): 폴더 지도, "무엇은 어디에", 구획 모양, 문서 규칙, 시험·배포 순서, 하지 말 것(비밀 값, GANT, BUILD_PROMPT). AI가 첫 번째로 읽는 지도.
- `BUILD_PROMPT.md`는 사용자가 요청할 때 맞춘다(지금 규칙 그대로).

## 5. 화면: SPA처럼 부드럽게 (같이 함)

- `core/web/static/shell.js`가 맡는다.
  1. **미리 받기**: 링크에 손가락이 닿으면(touchstart·hover) 그 페이지를 미리 받아 둔다.
  2. **본문만 갈아 끼우기**: 같은 사이트 링크는 JS가 받아 `#main`(과 앱바)만 바꾼다. 탭바·배경 유지. View Transition으로 움직임. 뒤로가기·스크롤 위치 챙김.
  3. **바뀐 부분만 고치기**: `Life.refresh()`가 지금 페이지를 다시 받아 달라진 노드만 고친다(입력 중인 글, 열린 접기, 스크롤, 앱 iframe 유지). 지금 27곳의 `location.reload()`를 모두 이것으로.
  4. **실시간**: 서버가 SSE(`/api/events`)로 "앱 12 기록 바뀜", "채팅 답 옴", "브리핑 바뀜"을 보낸다. 화면이 `data-live="app:12"`처럼 듣고 있으면 3번으로 고친다.
  5. 자주 누르는 곳(체크, 좋아요, 순서)은 누르는 즉시 바꾸고 서버는 뒤에서.
- **페이지 JS 규칙**: 페이지마다 `Life.page("chat", { mount(root) {…}, unmount() {…} })`로 등록한다. 본문이 바뀌면 shell이 mount를 다시 부른다. `DOMContentLoaded`에 직접 붙이지 않는다.
- 지원 안 되는 경우(오류, 다른 사이트, 로그인 페이지)는 그냥 페이지 이동.

## 6. 진행 방법 (하루 목표, 병렬)

| 단계 | 누가 | 하는 일 | 끝 |
|---|---|---|---|
| **0. 뼈대** | Claude(이 세션) | 새 폴더 만들기, **파일을 그대로 옮기고**(내용 수정 없이) import만 고침, `app.py`를 구획별 `routes.py`로 기계적으로 나눔, `me_repo` 나눔, 프롬프트 찾기, `Life.page`·`Life.refresh` 껍데기(처음엔 새로고침으로 동작), 보고 양식 계약 파일, 시험 폴더 옮김 | 전체 시험 통과, 커밋 |
| **1. 구획 정리** | 병렬 세션 4개, 각자 git worktree | 자기 구획 안에서만: 큰 파일 나누기, 보고 양식 구현, 페이지 JS를 `Life.page`로, reload→`Life.refresh`, 자기 챕터 문서 쓰기, 시험 | 구획 시험 통과, 브랜치 커밋 |
| | 세션 A | `apps/benefits` | |
| | 세션 B | `apps/stocks` + `tools/ui` + `tools/toolkit` | |
| | 세션 C | `tools/appkit` (+ 마무리, 완전히 지우기를 앱 메뉴에, 앱 기능들을 기능 목록에) | |
| | 세션 D | `assistant/*` (chat에서 builder 떼기, 채팅이 기능 목록을 쓰게, suggest에서 혜택·앱 챙기기 빼기, briefing이 보고 양식으로 그리기) | |
| **2. 합치기·화면** | Claude | 브랜치 넷 합치기, `shell.js` 진짜 구현(미리 받기·갈아 끼우기·고치기·SSE), `shell.css`, 공통 문서(`00`, `10~30`, 목차, CLAUDE.md) | 전체 시험 |
| **3. 최종 검사** | Claude | 전체 시험, 시험용 서버에서 모든 화면 모바일로 눌러 보기, 실서버 배포 | 배포 |

- **작업 자리**: 실서버가 이 저장소의 `src`를 직접 읽어 돈다. 그래서 `main`(실서버가 도는 폴더)은 건드리지 않고
  `refactor` 가지를 `.claude/worktrees/refactor`에 두고 거기서 일한다. 세션들은 `refactor`에서 가지를 딴다.
  배포 = 서버를 멈추고 `main`에 `refactor`를 합친 뒤 다시 시작. DB는 안 바뀌므로 되돌릴 때는 옛 커밋으로 돌아가면 된다.
- 세션끼리 같은 파일을 건드리지 않는다. 구획 밖이 필요하면 고치지 말고 메모로 남기고, 2단계에서 Claude가 맞춘다.
- 0단계가 끝나야 1단계를 시작한다(모두가 새 폴더 위에서 일하도록).
- 각 세션은 자기 구획의 시험만 고친다. 다른 구획 시험이 깨지면 멈추고 알린다.

## 7. 정한 것 (2026-12-10, 사용자 답)

1. 폴더 이름 `core / assistant / tools / apps` 좋음.
2. 판정 질문은 정부 혜택 소속, 답하는 창구는 비서.
3. 앱 마무리는 **앱 규격**(appkit)의 기능. 앱 메뉴(사용자가 직접)와 채팅(비서에게 지시)이 같은 기능을 부른다.
4. 제안은 주인이 알아야 할 것만: "안 본 혜택"과 "앱 챙기기"는 뺀다.
5. 모든 기능은 채팅으로도(3.1). 앱 완전히 지우기를 앱 메뉴와 채팅에.
