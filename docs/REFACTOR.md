# 리팩토링: 목표 구조와 진행 방법

상태: **끝남. 2026-12-10에 실서버에 배포함** (6장의 표, 검사한 것은 8장 끝). 기준 문서는 [PRODUCT.md](PRODUCT.md)의
"대전제"와 9장 "정한 것"이다. 왜 이렇게 나눴는지는 [DESIGN.md](DESIGN.md) 14장, 만든 결과가 계획과 달라진 곳은 이 문서 8장.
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
- **시험이 지킨다.** `tests/test_layers.py`가 모든 파일의 import와 템플릿의 `extends/include/from`을 읽어 방향을 검사한다.
  예외 목록(`KNOWN`, `KNOWN_TEMPLATES`)은 비었다. 새 위반은 시험이 막는다.
- 데이터 권한은 따로다: 만든 앱의 서버 코드는 도구 모음(`ctx`)으로 자기 기록만, "나만" 앱·계정 값 검사는 기능 함수 안에서 한 번.

**지킬 것**
- **동작은 그대로.** 바뀌는 것은 아래 다섯뿐이다(하다가 생긴 작은 차이는 8장).
  1. SPA처럼 부드러운 화면(5장, 사용자 결정).
  2. 비서 제안에서 "안 본 혜택"과 "앱 챙기기"를 뺀다(PRODUCT 9장 9). 혜택은 브리핑 탭, 앱 진행도 브리핑 탭.
  3. 보고 양식 통일: 홈·브리핑의 앱별 카드가 같은 템플릿을 쓴다(겉모습은 지금과 거의 같게).
  4. 모든 기능을 채팅으로도(3.1 기능 목록). 지금 채팅이 못 하는 기능(앱 공유 바꾸기, 날짜 알림 끄기, 보관·되살리기,
     완전히 지우기, 자동 작업 지금 실행, 혜택 상태 바꾸기, 설정 바꾸기 등)이 채팅으로도 된다.
  5. 앱 완전히 지우기를 앱 메뉴(만든 사람만)와 채팅에 둔다(PRODUCT 9장 10).
- **주소는 그대로.** 페이지·API 주소를 하나도 바꾸지 않는다(설치된 PWA, 푸시 링크, 북마크가 깨지지 않게).
- **DB는 그대로.** 파일 셋(정책·가족·구성원)과 테이블, 버전을 바꾸지 않는다. 코드에서 테이블을 다루는 파일만 구획별로 나눈다.
- **명령과 예약 작업은 그대로.** `life serve`, `life daily …`, `scripts\*.ps1`, "Life Server" 작업.
- **프롬프트 글은 그대로**(파일 자리만 옮김). 모델 호출 결과가 달라지지 않게. 예외는 채팅 프롬프트(`chat.md`)의 세 곳뿐이다:
  할 수 있는 일 목록, 앱이 알려 준 것, 다가오는 일(위 4번 "모든 기능을 채팅으로도"에 필요해서). 앱 코드 안내(`toolkit.md`)는
  시간 제한 한 줄을 실제와 맞췄다.
- 단계마다 전체 시험 통과 + 커밋. 실서버 배포는 마지막에 한 번.

## 1. 폴더 지도 (뼈대 단계에서 실제로 만든 모양)

```
src/life/
  boot.py, cli.py, cli_web.py, __main__.py   조립: 구획을 불러 등록하고 웹 앱·명령을 만든다 (방향 규칙의 예외)
  core/                       바탕 (맨 아래)
    config.py, context.py(Ctx: 누가 묻는지)
    db/        conn.py(연결·스키마·마이그레이션), schema_*.sql, kv.py(설정 값), util.py
    llm/       provider.py(프롬프트를 이름으로 찾기 포함), codex_cli.py, claude_api.py, fake.py, cancel.py, usage.py
    web/       server.py(문지기, render, 템플릿·정적 파일 찾기, 오류 화면), routes.py(로그인·푸시 구독·기능 실행), fmt.py
               templates/ base.html, _macros.html, error.html, login.html, setup.html
               static/   app.js(Life.*), motion.js, style.css, sw.js, manifest, icons
    auth.py    로그인·세션          push.py   웹 푸시 보내기·구독·아침 푸시 표시
    family.py  구성원·초대 데이터    profile/  칸 사전(fields), 조건 계산(eval), 저장(repo), 글(text), 화면 조각
    evidence.py 인용 확인           http.py   예의 바른 HTTP        doctext.py 문서를 글자로
    registry.py 앱 등록부           actions.py 기능 목록(화면·채팅 공용)
    report.py  보고 데이터 모양     events.py  구획 사이 알림
  tools/                      비서의 도구
    ui/        life-ui.css, life-ui.js, UI 모음 화면
    toolkit/   서버 코드 도구 모음 + toolkit.md
    appkit/    앱 규격: spec, store, screen(틀·검사·bridge), runner, jobs, code(코드·계정), project(진행),
               views(기본 화면), describe(프롬프트용 앱 글), finish(마무리), repo, routes, templates, static, prompts
  apps/                       일 (같은 깊이)
    benefits/  정부 혜택
      app.py(등록), views.py, routes.py, collect/, pipeline/, repo/(policy, member, runs), templates/, static/, prompts/
    stocks/    주식칼럼
      app.py(등록), gant.py, trend.py, routes.py, templates/, static/, prompts/
  assistant/                  비서 = 마스터 (맨 위)
    briefing/  고정 알림: 홈, 브리핑 탭, 아침 푸시, 다가오는 일, 주간 진행 (+ 보고 양식 템플릿)
    chat/      요청 창구: 대화 처리, 후보·적용, 파일 붙이기, 기록 찾기, 물어보기(ask), 채팅 화면
    builder/   앱 빌더: 묻기·기획서·코드 짜기·시험 실행·화면 짜기 (지금은 프롬프트만, 코드는 chat에서 떼어 올 것)
    suggest/   제안: 먼저 말 걸기, 관심사
    profile/   프로필 화면      family/  초대·구성원 화면      settings/  설정 화면(구획들이 낸 조각을 모음), 테마
tests/        src/life와 같은 모양. 공용 준비물은 tests/support, 모든 화면·API를 함께 보는 시험은 tests/web
```

### 1.1 모든 구획이 따르는 같은 모양

[docs/impl/00-ground-rules.md](impl/00-ground-rules.md) 2절이 기준이다. 요점:

- `routes.py`가 구획의 문이다: 경로와, 등록부(`core/registry`)·기능 목록(`core/actions`)에 올리는 것 전부.
- 템플릿·정적 파일·프롬프트는 **이름으로** 찾는다(`render(request, "item.html")`, `/static/chat.js`, `render_prompt("chat")`).
  어느 구획 폴더에 있든 되고, 이름이 겹치면 시작할 때 오류다. 그래서 주소가 하나도 안 바뀌었다.
- 설정 화면은 구획마다 낸 조각(`registry.add_settings_section`)을 순서대로 모아 그린다.

## 2. 옮긴 것 (끝남)

| 전 | 지금 |
|---|---|
| `web/app.py` (2,316줄, 경로 89개) | `core/web/server.py` + `core/web/routes.py` + 구획 10곳의 `routes.py` + `boot.py` (경로 89개 그대로) |
| `db/me_repo.py` (906줄) | 프로필→`core/profile/repo.py`, 혜택→`apps/benefits/repo/`, 채팅→`assistant/chat/repo.py`, 앱→`tools/appkit/repo.py`, 푸시 구독→`core/push.py`, kv→`core/db/kv.py` |
| `llm/prompts/`, `llm/schemas/` | 쓰는 구획의 `prompts/` (이름으로 찾음) |
| `pipeline/*`, `collect/*` | `apps/benefits/pipeline/`, `apps/benefits/collect/`, 채팅 쪽(chat, attach, lookup, ask)은 `assistant/chat/` |
| `apps/*`, `toolkit/*`, `stocks/*` | `tools/appkit/`, `tools/toolkit/`, `apps/stocks/` |
| 템플릿·JS·CSS | 구획의 `templates/`, `static/` (`style.css`는 아직 한 파일로 `core/web/static`) |
| 마무리(`chat._finish`) | `tools/appkit/finish.py` (`draft`, `apply`) |
| 문서 글자 뽑기(`collect/parse.py`의 앞부분) | `core/doctext.py` |
| `tests/…` | 구획 모양 (`tests/core`, `tests/tools/appkit`, `tests/apps/benefits/…`, `tests/assistant/…`) |

없앤 것: 파이프라인을 늦게 불러오던 장치(`_pipeline_module`, 503 "아직 준비 안 됨"). 이제 구획이 자기 모듈을 바로
import하고, import가 깨지면 서버가 시작할 때 드러난다(시험이 먼저 잡는다).

## 3. 보고 양식 (새로: 데이터 모양은 `core/report.py`, 그리는 템플릿은 `assistant/briefing/templates/_report.html`)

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

- 템플릿(`assistant/briefing/templates/_report.html`의 매크로): 타일, 다가오는 일 줄, 알림 카드, 진행 카드, 푸시 줄. 브리핑 탭·홈·아침 푸시·주간 알림이 모두 이것을 쓴다.
- 정부 혜택: tiles = 확인할 혜택·쓰는 혜택·질문, coming = 신청 기한, notices = 1등급 새 혜택·바뀜·끝나 가는 내 혜택.
- 주식칼럼: tiles = 오늘 컬럼·찾아본 종목, notices = 동향 정리 끝남.
- 만든 앱: appkit이 설계도에서 읽어 만든다(지금 `project.py`가 하는 일: 마감 날짜 칸 → coming, 완료 칸 → progress).
- 물어보기: 채팅이 묻고, 정부 혜택은 `answer_context(question)`(관련 항목과 원문)를 낸다. 다른 앱도 같은 이름으로 낼 수 있다.

### 3.1 기능 목록 (모든 기능은 채팅으로도)

화면 버튼과 채팅이 **같은 함수**를 부르게, 구획마다 `actions.py`에 할 수 있는 일을 등록한다.

```python
@action("app.finish", label="앱 마무리", confirm="card", params={"app_id": Param("int")})
def finish_app(ctx, app_id: int) -> dict: ...

@action("app.purge", label="앱 완전히 지우기", confirm="type_name", params={"app_id": Param("int")},
        confirm_name=app_name)
def purge_app(ctx, app_id: int) -> dict: ...
```

- 등록된 기능은 (1) 그 구획의 API 경로가 부르고 (2) 채팅 프롬프트에 "할 수 있는 일" 목록으로 들어가며, 채팅 답이
  "이 기능을 이 인자로"라고 고르면 **후보 카드**가 되어 사용자가 적용해야 실행된다(원칙 2: 조용히 바꾸지 않음).
- `confirm`: `none`(읽기, 열기), `card`(후보 카드의 적용), `type_name`(이름을 그대로 적어야 함: 완전히 지우기).
- 권한(만든 사람만, "나만" 앱, 관리자 전용)은 함수 안에서 한 번만 검사한다. 화면이든 채팅이든 같다.
  거절은 `ActionError(상태, 말)`. 화면의 새 버튼은 `POST /api/actions/{key}`(`Life.act`)를 불러도 된다.
- 시험: 기능마다 "화면 API로 부르기"와 "채팅 후보로 적용하기"가 같은 결과인지 하나씩.
- **예외 하나: 비밀 값.** 앱 계정(아이디·비밀번호)과 로그인 비밀번호는 채팅·AI를 거치지 않는다. 채팅은 "계정 넣기" 시트를
  여는 링크만 준다. 기능 목록에 `secret=True`로 표시한다.

## 4. 문서

- `docs/PRODUCT.md`: 기능과 기획(무엇을). 사용자와 같이 고친다.
- `docs/IMPLEMENTATION.md`: **목차만.** 챕터 번호, 제목, 코드 폴더.
- `docs/impl/<번호>-<구획>.md`: 챕터마다 한 파일. 코드 구획과 1:1. 번호는 층을 따른다(1x 바탕, 2x 도구, 3x 앱, 4x 비서).
  ```
  00-ground-rules   10-core   11-core-llm   12-core-web
  20-tools-ui   21-tools-toolkit   22-tools-appkit
  30-apps-benefits   31-apps-benefits-collect   32-apps-benefits-pipeline   35-apps-stocks
  40-assistant-briefing   41-assistant-chat   42-assistant-builder   43-assistant-suggest
  44-assistant-profile   45-assistant-family   46-assistant-settings
  ```
- 옛 한 파일짜리 글은 챕터로 다 옮기고 지웠다. 옛 글이 필요하면 `git show 6808e11:docs/IMPLEMENTATION.md`.
- `docs/DESIGN.md`(결정의 이유와 역사)는 그대로. `APP_CONTAINER.md`는 21·22·42 챕터로 흡수.
- 저장소 맨 위 `CLAUDE.md`: 폴더 지도, 규칙 요약, 일하는 순서, 하지 말 것. AI가 첫 번째로 읽는 지도.
- `BUILD_PROMPT.md`는 사용자가 요청할 때 맞춘다(지금 규칙 그대로).

## 5. 화면: SPA처럼 부드럽게 (같이 함)

- `core/web/static/app.js`(`Life.*`)가 맡는다. 뼈대에서는 이름만 있고 새로고침으로 동작한다. 2단계에서 진짜로 바꾼다.
  1. **미리 받기**: 링크에 손가락이 닿으면(touchstart·hover) 그 페이지를 미리 받아 둔다.
  2. **본문만 갈아 끼우기**: 같은 사이트 링크는 JS가 받아 `#main`(과 앱바)만 바꾼다. 탭바·배경 유지. View Transition으로 움직임. 뒤로가기·스크롤 위치 챙김.
  3. **바뀐 부분만 고치기**: `Life.refresh()`가 지금 페이지를 다시 받아 달라진 노드만 고친다(입력 중인 글, 열린 접기, 스크롤, 앱 iframe 유지). 지금 27곳의 `location.reload()`를 모두 이것으로.
  4. **실시간**: 서버가 SSE(`/api/events`)로 "앱 12 기록 바뀜", "채팅 답 옴", "브리핑 바뀜"을 보낸다. 화면이 `data-live="app:12"`처럼 듣고 있으면 3번으로 고친다.
  5. 자주 누르는 곳(체크, 좋아요, 순서)은 누르는 즉시 바꾸고 서버는 뒤에서.
- **페이지 JS 규칙**: 페이지마다 `Life.page("chat", { mount(root) {…}, unmount() {…} })`로 등록한다. 본문이 바뀌면 shell이 mount를 다시 부른다. `DOMContentLoaded`에 직접 붙이지 않는다.
- 지원 안 되는 경우(오류, 다른 사이트, 로그인 페이지)는 그냥 페이지 이동.
- **만든 결과**(계약은 `impl/12-core-web.md`): 4번 실시간은 서버가 무엇이 바뀌었는지 알리는 대신 그 사람의 DB 파일이
  바뀌었는지를 보고 "바뀜"만 알린다(새벽 작업처럼 다른 프로세스가 바꾼 것도 잡힌다). 화면은 `data-live` 표시 없이
  페이지를 다시 받아 달라진 곳만 고친다. 페이지 JS는 `Life.page(이름, {mount, update, unmount})`이고 `update`가 있어야
  제자리에서 바뀐다. 5번(누르는 즉시 바꾸기)은 다가오는 일 ✓와 혜택 카드처럼 원래 그렇게 하던 곳만 그대로다.

## 6. 진행 방법 (하루 목표, 병렬)

| 단계 | 누가 | 하는 일 | 상태 |
|---|---|---|---|
| **0. 뼈대** | 이 세션 | 폴더, 파일 옮김, `app.py`·`me_repo` 나눔, 프롬프트·시험 옮김, 등록부·기능 목록·보고·이벤트 계약, `Life.page`/`Life.refresh` 껍데기, 층 방향 시험, 규칙 문서 | **끝남** |
| **1. 구획 정리** | 병렬 세션 5개, 각자 git worktree | 자기 구획 안에서만: 큰 파일 나누기, 기능을 `actions.py`로, 페이지 JS를 `Life.page`로, reload→`Life.refresh`, 챕터 문서, 시험 | **끝남** |
| | 세션 A | `apps/benefits` | 끝남 |
| | 세션 B | `apps/stocks` + `tools/ui` + `tools/toolkit` | 끝남 |
| | 세션 C | `tools/appkit` (마무리·완전히 지우기를 앱 메뉴에, 앱 기능들을 기능 목록에) | 끝남 |
| | 세션 D | `assistant/chat` + `assistant/builder` (chat에서 builder 떼기, 채팅이 기능 목록을 쓰게) | 끝남 |
| | 세션 E | `assistant/suggest` + `profile` + `family` + `settings` (제안에서 "안 본 혜택"·"앱 챙기기" 빼기) | 끝남 |
| | 이 세션(같은 시간에) | 보고 양식을 끝까지(홈·브리핑·아침 푸시·주간), `core` 문서 | 끝남 |
| **2. 합치기·화면** | 이 세션 | 가지 다섯을 합치기, 화면 전환·바뀐 부분만 고치기·실시간(SSE) 구현, 남은 층 위반 0으로 | **끝남** |
| **3. 최종 검사** | 이 세션 | 전체 시험, 시험용 서버에서 모든 화면을 모바일 크기로 눌러 보기, 실서버 배포 | **끝남** |

세션을 넷에서 다섯으로 늘린 이유: 비서 쪽이 가장 크다(`chat.py` 한 파일이 1,000줄이 넘고 빌더가 그 안에 있다).
채팅·빌더와 나머지 비서 화면(제안·프로필·가족·설정)은 건드리는 파일이 겹치지 않아 따로 돌릴 수 있다.

- **작업 자리**: 실서버가 이 저장소 `main`의 `src`를 직접 읽어 돈다. 그래서 `main`은 건드리지 않고
  `refactor` 가지를 `.claude/worktrees/refactor`에 두고 거기서 일한다. 세션들은 `refactor`에서 가지를 딴다.
  배포 = 서버를 멈추고 `main`에 `refactor`를 합친 뒤 다시 시작. DB는 안 바뀌므로 되돌릴 때는 옛 커밋으로 돌아가면 된다.
- 세션끼리 같은 파일을 건드리지 않는다. 구획 밖이 필요하면 고치지 말고 보고에 적고, 2단계에서 맞춘다.
- 홈·브리핑(`assistant/briefing`), `core/`, `tests/web`, `tests/test_layers.py`, `boot.py`는 이 세션 것이다.
- 층 위반으로 남았던 것(비서가 혜택·주식 앱을 직접 읽던 곳 넷)은 보고 양식과 기능 목록이 들어가면서 0이 되었다.

## 7. 정한 것 (2026-12-10, 사용자 답)

1. 폴더 이름 `core / assistant / tools / apps` 좋음.
2. 판정 질문은 정부 혜택 소속, 답하는 창구는 비서.
3. 앱 마무리는 **앱 규격**(appkit)의 기능. 앱 메뉴(사용자가 직접)와 채팅(비서에게 지시)이 같은 기능을 부른다.
4. 제안은 주인이 알아야 할 것만: "안 본 혜택"과 "앱 챙기기"는 뺀다.
5. 모든 기능은 채팅으로도(3.1). 앱 완전히 지우기를 앱 메뉴와 채팅에.

## 8. 결과: 계획과 달라진 곳, 작은 차이, 남긴 것 (2026-12-10)

**새 주소 넷**(있던 주소는 하나도 바꾸지 않았다)

| 주소 | 무엇 |
|---|---|
| `POST /api/actions/{key}` | 기능 목록의 기능을 그대로 부른다(`Life.act`). 구획의 옛 API 경로도 같은 함수를 부른다 |
| `GET /api/events` | 열린 화면이 "데이터가 바뀜"을 듣는 줄 |
| `POST /api/apps/{id}/purge` | 앱 완전히 지우기(앱 이름을 같이 보냄) |
| `POST /api/nudges/seen` | 채팅 화면이 비서 메시지를 "봤음"으로 알림(전에는 채팅을 여는 GET이 표시했다) |

**하다가 생긴 작은 차이**

- 지운 앱의 번호를 다시 쓰지 않는다. 완전히 지운 뒤 남은 폴더·계정 값은 서버가 시작할 때 치운다(앱이 없는 번호만).
- 관리자만 하는 일을 다른 구성원이 하려 하면 어디서나 "관리자만 할 수 있어요."로 거절한다.
- 비밀번호 바꾸기에서 지금 비밀번호를 틀리면 로그인처럼 센다(15분에 다섯 번).
- 앱의 서버 코드가 다른 앱의 기록을 고치려 하면 거절한다(지우기는 전부터 막혀 있었다).
- 혜택 항목 화면의 물어보기 칸이 그 화면에서 동작한다(전에는 그 화면에 스크립트가 없어 눌러도 아무 일도 없었다).
- 앱의 "자동 작업 · 계정" 시트에서 지금 실행과 계정 지우기가 거절되면 까닭을 알려 준다(전에는 아무 표시도 없었다).
- 도구 모음의 "새로 생긴 것"(`ctx.diff`)이 한 번에 같은 것이 두 번 들어와도 한 번만 기억한다.
- 설정의 "첫 화면" 카드가 다른 카드들처럼 제자리에서 바뀐다.

**남긴 것**(전부터 그랬고, 이번에 바꾸지 않았다)

- 앱 "되돌리기"는 설계와 화면만 되돌리고 서버 코드는 그대로 둔다. 코드의 이전 판이 설계의 이전 판과 짝이 맞는다는
  보장이 없어서, 고치려면 둘을 한 묶음으로 저장하게 바꿔야 한다.
- 앱 폴더의 `logs/`는 만들어지지만 아무도 쓰지 않는다(실행 줄은 실행 결과로 돌아간다).
- 주식칼럼 티커 화면은 만드는 중인 동향을 스스로 묻고, 실시간 갱신은 받지 않는다.
- 앱 화면과 주식칼럼 화면의 CSS 일부가 바닥의 `style.css`에 남아 있다.
- `README.md`의 설명은 정부 혜택만 있던 때의 글이다(문서 표만 고쳤다).
- 혜택 화면 브리핑의 "답을 기다리는 질문이 N건" 줄은 브리핑을 만든 때의 숫자다. 그 뒤에 답해도 다음 브리핑까지
  그대로이고, 화면 머리의 숫자만 지금 것이다.

**최종 검사에서 한 것** (2026-12-10)

- 전체 시험 통과(`scripts/partest.py`), 안 쓰는 이름 0, 문서-코드 이름 검사.
- 시험용 서버(가짜 모델)에서 모바일 크기로 모든 화면을 눌러 봄: 화면 이동과 뒤로 가기·스크롤 위치, 다른 프로세스가
  바꾼 데이터가 열린 화면에 제자리에서 반영되는 것, 새 빌드면 통째로 다시 읽는 것, 혜택 카드와 되돌리기, 질문 답하기,
  앱 기록 저장, 앱 메뉴의 완전히 지우기(이름을 정확히 적어야 눌림), 채팅 카드(가족 초대, 앱 완전히 지우기, 보관,
  되살리기, 혜택 처리 상태, 다가오는 일 숨기기, 테마, 알림 시험, 비밀번호는 화면 링크만).
- 눌러 보다 고친 것 둘: 채팅의 "화면에서 하기" 링크가 설정의 그 카드로 간다(`/settings#account`, `/settings#push`).
  채팅에서 알림 시험을 보내면 "했어요" 대신 화면과 같은 네 가지 결과 중 하나를 말한다.
- 실제 데이터의 사본(읽기만 해서 복사, 끝나고 지움)으로: 두 구성원으로 화면과 조회 83개가 모두 열렸고, 읽기만으로
  바뀐 줄이 없었다. 리팩토링 전 코드와 지금 코드로 같은 사본에서 `life status`, `run-daily --steps brief`, 아침 알림과
  주간 알림 문구를 만들어 비교했더니 출력과 모든 DB 표가 같았다.
- 배포: DB 구조는 그대로(마이그레이션 없음), 예약 작업 셋의 명령도 그대로. DB는 `data/*.before-refactor-20261210.bak`으로
  백업했다. 서버를 멈추고 `main`을 빨리 감기로 옮긴 뒤 다시 켰고 `healthz`가 200으로 답했다.
- 못 한 것: 진짜 모델을 부르는 확인(채팅 프롬프트에 더한 세 곳)은 사용량이 들어 하지 않았다. 실서버에 로그인해서
  눌러 보는 것도 하지 않았다.
