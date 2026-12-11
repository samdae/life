# 작업 계획: React 전환 + 앱 실행 구조 바꾸기 + 홈서버 이전 준비

2026-12-10 밤 시작. 사용자 지시: "지금 커밋되지 않은 3항목 + 리액트 전환 + 백엔드 구조 변경을 모두 진행, 작업 내용을
문서로 먼저 쓰고 결과가 나오면 하나씩 체크해서 끝내자", 이어서 "홈서버 이전 가능하게 하는 다섯 가지도 넣고 진행".

**이 문서가 기준이다.** 세션이 압축되면 이 문서를 먼저 읽고 `[ ]`가 남은 첫 항목부터 잇는다. 한 항목이 끝나면
`[x]`로 바꾸고, 해당 커밋 해시를 옆에 적는다. 계획이 바뀌면 이 문서를 먼저 고친다.

---

## 0. 이어서 할 때 알아야 할 것

- 작업 장소: worktree `…\life\.claude\worktrees\merge-trial`, 가지 `merge-trial`. `main`(실서버가 도는 체크아웃)은
  배포 때만 바뀐다(00 챕터 10절). 레포에 원격 없음.
- 파이썬: `"$USERPROFILE/.life/venv/Scripts/python.exe"`, `PYTHONPATH=src`. 전체 시험 `python scripts/partest.py -n 10`
  (2분쯤), 이름 검사 `scripts/docnames.py`(원래 있던 7개는 괜찮음)·`scripts/names.py`.
- React 빌드: `npm run build`(tsc 검사 + vite). 결과 `src/life/core/web/static/life-react.js`는 커밋한다(배포에 Node 불필요).
  `tests/web/test_react_build.py`가 빌드가 소스와 맞는지 본다 → **ts/tsx를 고치면 꼭 다시 빌드**.
- 실데이터 `%USERPROFILE%\.life`에는 시험 데이터를 쓰지 않는다. 화면 확인은 scratch `LIFE_HOME`(scratchpad의
  `verify-home`)과 8064 포트 미리보기(`.claude/launch.json`을 잠깐 만들고 끝나면 지움).
- 비밀(`<life home>\secrets\`, 인증 파일, 토큰)은 읽거나 출력하지 않는다. 코드가 넘길 뿐.
- 커밋 끝줄: `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. push 없음.
- 사용자에게는 한국어 반말, 중간보고는 "전체 N단계 중 M단계까지 끝, 지금 K단계".
- 확인된 환경(12-10): Docker Desktop 27.5 깔림(WSL2, 엔진은 꺼져 있을 수 있음 → 켜야 함), WSL Ubuntu-22.04,
  Claude Code 2.1.41(호스트), Node 25, RAM 31GB.

### "커밋되지 않은 3항목"
사용자가 앞서 시킨 세 가지 — ① 채팅은 맨 아래에서 시작 ② 앱 만들 때 되묻기 카드는 헤더 아래 보기 좋게
③ 설정의 관심사는 목록에서 여러 개 + 글. `merge-trial`에 커밋(bebe925, 99409fa)됐지만 **main·실서버에는 아직 없다**.
이 작업 전체와 함께 마지막에 배포한다(배포 전 사용자에게 묻기). 채팅이 React로 바뀌었으므로 ①②는 React 채팅에서
다시 확인한다(단계 A1).

---

## A. React 전환

방식(이미 정해져 돌아가는 것, 브라우저 일·채팅에 적용됨):
- 서버: `core/web/server.page(request, name, data, title=, tab=)` → `react.html`(base.html + JSON `data-page-data` +
  `<div data-react-root data-native>`).
- 화면: `<구획>/ui/<이름>.page.tsx`에서 `definePage(name, Component, {live?, start?, updated?})`. 공용은 `core/web/ui`
  (life.ts api/act/refresh/go/toast/confirm/ui, fmt.ts, page.tsx has/cx/ErrorLine/useBusy/BusyButton/messageOf, badge.tsx),
  앱 틀은 `tools/appkit/ui/frames.tsx`(PreviewFrame, AppFrame).
- 원래 템플릿의 class·id·data-*·글을 그대로 옮긴다(시험이 그 DOM을 본다). Jinja 참/거짓은 `has()`.
- 시험: `RenderingClient`가 React 화면을 Chromium으로 그려 준다(별도 스레드). 서버 문서 그대로는 `client.raw(url)`,
  속성 순서와 무관한 검사는 `has_tag(html, tag, **attrs)`. 그려진 DOM은 빈 속성이 `attr=""`, `&#39;`는 `'`.
- 껍데기(base.html·app.js·탭바·motion.js·sw.js·life-ui.js)는 그대로 둔다. 페이지 본문만 React.
- login·setup·join·error는 **JS 없이도 떠야 하는 화면**이라 서버 그리기로 남긴다(이유를 12 챕터에 적음).

- [x] A0. 틀: package.json·vite·tsconfig, server.page, react.html, boot.tsx, core/web/ui, RenderingClient — 32a4911
- [x] A0. 브라우저 일 2화면(browse, browse_task) — 32a4911
- [x] A0. 채팅 화면 코드(chat.page.tsx·turn.tsx·cards.tsx·nudges.tsx·context.ts), 옛 chat.html·chat*.js 지움 — 32a4911
- [x] A1. 채팅 시험 다시 돌려 통과(tests/assistant/chat, tests/assistant/suggest), 화면 확인(맨 아래 시작, 되묻기 카드 — 확인만(코드 변경 없음)
      헤더 아래, 진행 바, 사진 첨부, 멈추기)
- [x] A2. 물어보기: ask.html·ask_plain.html·ask.js → `assistant/chat/ui/ask.page.tsx`(ask, ask_plain) — d5b13e5
- [x] A3. 홈·브리핑: home.html·briefing.html·_briefing·_report + home.js·coming.js → `assistant/briefing/ui/` — ed0dca3
- [x] A4. 프로필: profile.html·core/profile/_profile.html + profile.js·fields.js(공용 칸 부품 → `core/profile/ui/fields.tsx`) — fd3a380
- [x] A5. 설정: settings.html + 모든 `_settings_*` 칸(about·models·push·theme·usage, family의 account·family,
      suggest의 assistant, profile의 me, appkit의 archived·deleted, benefits의 kinds·runs, briefing의 home) + settings.js·
      family.js·suggest.js·apps-settings.js·home-prefs.js. 등록부 `add_settings_section(key, order, template, context, script)`
      → React에서는 칸마다 `defineSettingsSection(key, Component)`(구획 ui/에), 서버는 칸별 context를 JSON으로 묶어 보냄.
      registry의 template/script 자리를 React 칸 이름으로 바꾼다. — 67e0f49
- [x] A6. 혜택: benefits·filtered·item·wallet·sysapp·app_benefits·questions + _benefits + benefits.js·questions.js → `apps/benefits/ui/` — 6553633
- [x] A7. 주식: stocks_columns·stocks_column·stocks_ticker·stocks_trend(+stocks_base·_stocks) + stocks.js → `apps/stocks/ui/` — aace190
- [x] A8. 앱: app.html·app_screen.html·_appbar + apps.js·appframe.js(LifeFrame) → `tools/appkit/ui/` — 3564b04
- [x] A9. 부품 모음: tools/ui/ui.html + gallery.js → `tools/ui/ui/gallery.page.tsx`(React 부품도 보여 줌) — da8d41e
- [x] A10. 시험 규칙 정리: tests/web/test_page_scripts.py 등 옛 page script 규칙을 React 규칙(definePage·금지어·타이머 정리)으로, — 2c57830
      `_macros.html`처럼 안 쓰게 된 것 지우기, 층 규칙(tests/test_layers.py)이 ts import도 보게
- [x] A11. 문서: CLAUDE.md(지도·화면 규칙), 00 챕터 7절, 12 챕터(React 틀·서버 그리기로 남긴 화면), 각 구획 챕터의 — 879ccbb
      "Page scripts" 절, DESIGN.md. 없앤 `/static/<이름>.js` 목록을 12 챕터에 적는다

## B. 홈서버로 옮길 수 있게 (다섯 가지 규칙)

1. 모든 상태는 life 홈 한 곳. 2. backup/restore 명령. 3. 코드는 git에서 다시 만들 수 있게. 4. life 본체도 리눅스에서.
5. 기계마다 다시 할 일은 문서 한 장.

- [x] B1. 경로 점검: DB·설정 파일에 호스트 절대 경로가 들어가는 곳이 없는지(첨부는 이미 상대 경로). 있으면 life 홈 기준 — 55cf80f
      상대 경로로 바꾸고 이전 값도 읽게. 시험 추가.
- [x] B2. `life backup <파일>`: 서버가 돌아도 안전하게(sqlite online backup API로 me.db·policy.db·members/*.db), — a9a97a1
      그 밖에 life.toml·models.json·secrets/·apps/·data/raw·data/text·dev/(개발 세션 기록)·푸시 VAPID 키. venv·logs·work·
      *.bak는 뺌. 묶음 안에 목록(manifest.json: 버전, 만든 때, 파일·해시).
- [x] B3. `life restore <파일> [--home 경로]`: 빈 홈에만 풀고(아니면 거절, `--force`로만), 해시 확인, DB 버전 확인. — a9a97a1
      시험: scratch 홈 → backup → 다른 scratch 홈에 restore → 서버가 뜨고 데이터가 같다.
- [x] B4. 리눅스에서 돈다: 윈도우 전용 부분(codex/agy 찾기, CREATE_NO_WINDOW, benefits runs)이 리눅스에서 막히지 않는지, — 00c0b71
      `Dockerfile.life` + 리눅스 컨테이너에서 전체 시험을 돌리는 `scripts/linux_check.py`(Playwright 이미지 사용).
- [x] B5. `compose.yaml`: life 본체 + (선택)cloudflared. 앱 실행 컨테이너는 life가 그때그때 띄운다(리눅스에서는 docker — 00c0b71
      소켓을 life에만 줌). 노트북에서는 지금처럼 life를 로컬로 돌린다.
- [x] B6. `docs/HOMESERVER.md`: 옮기는 순서(backup → 새 기계 준비 → restore → 로그인 다시: Codex·Claude·Gemini → — 00c0b71
      터널 인증 옮기기 → 확인), 알려진 위험(Antigravity 리눅스 미확인, GANT 따로, ARM이면 번거로움).
- [ ] B7. **사용자 결정 필요**: git 원격(비공개 GitHub 또는 나중의 홈서버). 레포를 OneDrive 밖으로 옮길지(배포 때). (12-11: 마지막 F3에서 배포와 함께 묻는다)
      12-11: 원격은 됨 — 사용자 요청으로 공개 `samdae/life`(지인 공유용). 올리기 전에 기록 전체를 다시 씀: 작성자는
      GitHub noreply, 실명·실제 도메인·사는 시군구는 모든 커밋에서 뺌(예시 지역은 고양시 일산동구), 키·토큰·데이터는
      원래 없음. 옛 비공개 저장소는 `samdae/life-private-old`로 이름만 바꿔 둠, 로컬 옛 기록은 `backup/main-before-public`.
      이 저장소의 git 작성자 설정도 noreply로 바꿈. OneDrive 밖 이동은 아직.

## C. 앱 실행 구조: 컨테이너 + life API

결정(12-10 밤, 사용자와 합의):
- 앱 하나 = 폴더 하나 = 컨테이너에서 돈다. **앱은 DB에 직접 붙지 않는다** — 기록·알림·계정·AI는 life API로.
- 우리 집 앱의 소스는 **life 홈**(`<life home>/apps/<id>/src/`, 앱마다 git)에 둔다. 제품 레포에 넣지 않는 이유:
  지인 설치본에 우리 집 앱이 섞이지 않고, 백업·이전이 데이터와 같이 되고, main은 배포 때만 바뀐다는 규칙이 지켜진다.
  개발 컨테이너 안에서는 제품 레포 `apps/` 아래에 겹쳐 보이게 마운트해서 모노레포처럼 CLAUDE.md가 다 먹는다.
- 앱 폴더에는 일반 파일만(files/, state/). 앱 전용 sqlite는 두지 않는다(윈도우 바인드 마운트에서 잠금 문제). 그래서
  backup은 life 홈을 묶으면 끝.
- 지금의 앱 모양(spec·화면·app.py·toolkit Ctx)은 그대로 쓴다. 바뀌는 것은 **어디서 도는가**(컨테이너)와
  **누가 짜는가**(D: Claude Code).
- Docker가 없는 설치본은 지금처럼 프로세스로 돈다(runtime = auto|container|process).

- [x] C1. 지금 구조 읽기: appkit runner/code/jobs/actions/screen/repo, toolkit ctx/records/http/browser/run — 어디가 — 9a1801f
      DB·파일·비밀에 직접 닿는지 표로 이 문서 아래(부록 1)에 적기
- [x] C2. `sdk/life_app`(설치 가능한 패키지, life를 import하지 않음): toolkit Ctx의 원격판. 기록·알림·계정·AI·뉴스는 — 9a1801f
      life API로, http·브라우저·파싱·diff·files는 컨테이너 안에서. 시험 실행(test)은 지금처럼 기록은 메모리, 알림은 모음.
      toolkit와 같은 API(`ctx.http`, `ctx.records`, …)라 기존 app.py가 그대로 돈다.
- [x] C3. life 쪽 앱 API `/internal/apps/…`: 실행마다 토큰(앱·회원·실행 범위, 짧은 수명), 터널로 들어온 요청 — 9a1801f
      (Cf-Connecting-Ip 등)은 거절, 비밀 값은 그 앱 계정만. 시험.
- [x] C4. 이미지: `docker/app-base.Dockerfile`(python + requests·bs4·playwright+chromium + sdk), 앱에 requirements.txt가 — 1aa55a5
      있으면 `life-app-<id>:<해시>` FROM base. 실행 규칙은 life가 정함: 호스트 마운트는 그 앱의 src(읽기)·files·state만,
      포트 공개·privileged·docker 소켓 없음, 메모리·CPU 상한, `--rm`.
- [x] C5. runner에 컨테이너 백엔드: 지금의 run 요청 JSON을 그대로 컨테이너 안 `python -m life_app.run`에 넘김. — 9a1801f
      `apps.runtime` 설정(auto: docker 엔진이 살아 있으면 container). 시험 실행도 컨테이너로.
- [x] C6. 앱 소스 자리 옮기기: `<life home>/apps/<id>/app.py` → `<life home>/apps/<id>/src/app.py`(+spec.json 사본, — 9a1801f
      screen.html 사본, tests/), 앱마다 git 저장소(life가 커밋). 옛 자리는 읽어서 옮김(마이그레이션, 시험).
- [x] C7. Docker 엔진 켜기·확인(사용자 PC의 Docker Desktop), 실제 앱 하나를 컨테이너로 돌려 확인(scratch 홈). — 1aa55a5
- [x] C8. 문서: 21·22 챕터, APP_CONTAINER.md, 00 챕터 층 규칙(sdk 층 추가: 앱 코드는 sdk만 import). — 9a1801f

## D. 앱 만들기 엔진: Claude Code (컨테이너 안, Agent SDK)

결정: 앱 만들기·고치기 요청은 **첫 마디부터 Claude Code 세션**이 받는다. 지금 빌더(Opus 설계 → Sonnet 코드 → Codex
정제, API 단발 호출)는 이 엔진으로 바뀐다. 채팅 모델(Codex)은 "앱 만들기·고치기인가"만 가른다.

- 개발 컨테이너 `life-dev` = app-base + Claude Code + `claude-agent-sdk` + 드라이버(`docker/dev/drive.py`).
- 마운트: 제품 레포(main 체크아웃) 읽기 전용 `/work/life`, 그 앱의 src 쓰기 `/work/life/apps/<이름>`, 세션 기록
  `<life home>/dev/claude` → `/root/.claude`(resume용, 백업에 포함), 전역 CLAUDE.md 읽기 전용(있으면).
- 인증: `<life home>/secrets/claude-code.token`(`claude setup-token`으로 사용자가 만듦, 구독) → 없으면
  `secrets/anthropic.key`(API 키)로. 값은 환경변수로만 넘기고 어디에도 안 찍는다.
- **채팅 한 턴 = 컨테이너 한 번 실행**(`docker run --rm -i`): 입력 {prompt, session_id, mode: plan|build|fix},
  출력 JSON 줄 {progress|ask|plan|done|error}. 질문(AskUserQuestion)과 계획 승인(ExitPlanMode)은 가로채서 그 턴을
  끝내고 채팅 카드로 보여 준다 → 사용자가 답하면 다음 턴이 같은 세션을 resume. 오래 기다리는 컨테이너가 없다.
- SDK 옵션: system_prompt preset "claude_code" + append(상대는 개발자가 아닌 가족, 한국어, 쉬운 말, 질문은 객관식),
  `setting_sources=["user","project"]`(이게 없으면 CLAUDE.md·스킬이 안 먹음), 권한은 콜백/훅으로 다 허용하되 두 도구만 가로챔.
- 실력은 스킬에: `.claude/skills/life-app/SKILL.md`(사이트 먼저 열어 DOM·네트워크 확인 → 수집기 → 진짜 사이트로 시험 →
  화면 → 앱 시험 → 보고), `apps/CLAUDE.md`(앱 모양·sdk·시험 명령, "전체 시험 돌리지 마"), 루트 CLAUDE.md는 공통만.
- 계획 카드에 필요한 이름·아이콘·색·할 수 있는 것·기록·자동 작업·계정은 계획 글 안의 정해진 JSON 블록으로 받는다.
- 끝났다는 말은 믿지 않고 life가 관문을 다시 돈다(C의 시험 실행). 통과해야 미리보기 → "이대로 만들기"로 앱이 생긴다.

- [ ] D1. 스파이크: Docker 엔진 켜고 `life-dev` 이미지, 컨테이너 안 Agent SDK가 인증·CLAUDE.md·스킬을 먹는지,
      AskUserQuestion·ExitPlanMode 가로채기, resume이 컨테이너를 바꿔도 되는지. 결과를 부록 2에 적기.
      막히면 이 절을 고친다.
- [x] D2. 드라이버(drive.py)와 life 쪽 `assistant/builder/engine.py`(컨테이너 실행·이벤트 읽기·취소), 시험(가짜 드라이버). — 7698402
- [x] D3. 채팅 연결: build 요청 → 엔진 plan 모드 → 질문 카드(ClarifyCard 모양 그대로) 또는 계획 카드(PlanCard) → — 7698402
      만들기 → build 모드 → 관문 → 미리보기 카드 → 적용. 진행 바는 이벤트로. 멈추기는 컨테이너 중지.
      앱 고치기("가계부에 칸 넣어줘")는 그 앱 세션 resume.
- [x] D4. 스킬·apps/CLAUDE.md·채팅 프롬프트(옛 "바깥 사이트 지켜보는 앱은 못 만든다" 줄 지우기, 앱은 예약 수집· — 7698402
      바깥 사이트 읽기·조건 알림을 할 수 있다고 쓰기).
- [x] D5. 옛 빌더 정리: Claude Code를 못 쓰는 설치본(토큰·키·Docker 없음)은 옛 빌더로 떨어지게 둘지 결정해 적고 구현. — 7698402
- [ ] D6. 실전: 경매 앱 요청을 scratch 홈에서 끝까지(질문 → 계획 → 만들기 → 시험 실행 → 켜기).
- [x] D7. 문서: 42 챕터 새로 쓰기, 41 챕터(채팅과 엔진), PRODUCT/DESIGN 필요한 곳. — 7698402

## E. 스스로 고치기

- [x] E1. 예약 작업이 연속 실패(지금 3번이면 멈춤)하거나 평소와 달리 0건이면 → 그 앱 세션을 fix 모드로 resume(로그· — 7698402
      최근 실패를 줌) → 관문 → 통과하면 새 판으로 바꾸고 주인에게 "고쳤어요"(되돌리기 버튼), 안 되면 "못 고쳤어요".
      하루 횟수 상한.
- [x] E2. 이전 판으로 되돌리기(앱 git의 이전 커밋), 시험. — 7698402
- [x] E3. 기존 앱(옛 빌더로 만든 것)은 누가 고쳐 달라고 할 때 새 자리(src/)로 옮겨 엔진이 이어받음. — 7698402

## F. 마무리

- [x] F1. 전체 시험 통과, React 빌드 확인, 폰 크기 화면 확인(scratch 홈) — d619145
- [x] F2. 커밋 정리, IMPLEMENTATION.md 목차, 메모리 갱신 — d619145
- [x] F3. 배포할지 사용자에게 묻기(3항목 + 이 작업 전부). 12-11 07:25 배포함(main ff, healthz 200). 배포 전에
      재기동 보완을 넣음: 작업 도중 재기동으로 끝 없는 실행은 INTERRUPTED로 끝내 다시 돌게, 이 홈의 남은 컨테이너
      정리(라벨 life.home·life.boot). 엔진 로그인은 지금 anthropic.key(API 과금), 구독 토큰은 아직 없음. — b4d8c41
      배포 순서는 00 챕터 10절. Docker 엔진이 실서버 PC에서
      켜져 있어야 컨테이너 앱이 돈다(꺼져 있으면 process로 떨어짐).

---

## 부록 1. 지금 앱 코드가 무엇에 직접 닿나 (C1에서 채움)

12-11 읽은 것: `tools/appkit/runner.py`(요청 JSON을 work/에 쓰고 `python -m life.tools.toolkit.run`을 앱 폴더에서
띄움, 환경 변수 그대로 + `LIFE_HOME`, `PYTHONPATH`=life의 src), `tools/toolkit/{ctx,records,http,sources,browser,run}.py`,
`tools/appkit/code.py`(코드·계정 파일), 부르는 곳 4군데(`appkit/jobs.py` 예약, `appkit/routes.py` life.call,
`assistant/builder/code.py` 시험 실행, `assistant/chat/routes.py` 미리보기의 기능 실행).

| Ctx의 것 | 지금 닿는 곳 (같은 프로세스 권한: life 홈 전체를 읽고 쓸 수 있음) | 컨테이너에서 |
|---|---|---|
| `records/store/update/remove/get/set` | `connect_member` → 회원 DB, `appkit.store`(spec 검사) / 시험은 메모리 | life API (life 쪽이 같은 코드로) |
| `notify` | 회원 DB + `core.push.send_push`(VAPID 개인키 `secrets/`) / 시험은 모음 | 모음은 컨테이너, 보내기는 life API |
| `account` | `secrets/members/<m>/apps/<a>/<key>.json` 직접 읽기 | life API: 그 앱·그 회원 것만, 시험은 없음 |
| `ai`, `extract` | `core.llm` 공급자(Codex CLI·로그인·`llm.lock`) | life API (횟수 상한도 life 쪽에서 다시) |
| `diff` | `<앱>/state/diff-*.json` | 컨테이너 안, state 마운트 |
| `files` | `<앱>/files/` | 컨테이너 안, files 마운트 |
| `http`, `sources.google_news` | 인터넷 (requests, urllib) | 컨테이너 안 |
| `browser` | 이 PC의 Playwright Chromium | 컨테이너 안 (이미지에 Chromium) |
| 코드 import | `from life.toolkit import AccountMissing` (life 패키지 전체가 import 가능) | `life_app`만. 옛 이름은 실행기가 별칭으로 |

확인한 것: Docker Desktop의 컨테이너에서 `host.docker.internal:<포트>`로 이 PC의 127.0.0.1에만 열린 life 서버에
닿는다(8054·8064 둘 다 200). 같은 이유로 앱 컨테이너는 이 PC의 다른 로컬 서버에도 닿을 수 있다 — life API는
실행 토큰으로 막지만 다른 서버(GANT 8035 등)는 각자의 인증에 맡긴다(위험으로 적어 둠).

설계(C2~C5):
- `src/life_app/`(life를 import하지 않는 맨 아래 패키지): `errors`, `http`, `sources`, `browser`는 toolkit에서 이리로
  옮기고 toolkit의 같은 이름 모듈은 이 모듈 자체를 가리킨다(`sys.modules` 별칭: import·monkeypatch가 그대로).
  `base.BaseCtx`: 로그·soup/select/text·diff·store 규칙·알림 모음과 상한·ai 횟수·browser. 바깥에 닿는 것 넷
  (`_records`, `_ask`, `_push`, `_account`)만 하위 클래스가 채운다. `remote.Ctx`: 그 넷을 life API로.
  `run.execute(req, make_ctx)`: 함수 하나 실행(프로세스판·컨테이너판 공용), `python -m life_app.run`: 컨테이너판
  (요청은 stdin, 답은 stdout 마지막 줄).
- life 쪽: `toolkit.Ctx(BaseCtx)`가 넷을 직접(DB·공급자·push·계정 파일). 앱 API는 실행마다 세션 하나 =
  `toolkit.Ctx` 하나(토큰 → 세션), `POST /internal/apps/run/{op}` (Bearer 토큰, Cf-Connecting-Ip가 있으면 거절).
- 프로세스판은 지금처럼(테스트·Docker 없는 설치본). 컨테이너판은 서버가 듣는 포트를 알 때만(서버 안에서 돌 때).

C7 확인(12-11, scratch 홈, Docker Desktop 27.5): 이 프로세스 안의 life 서버(127.0.0.1:18077) + 진짜 컨테이너
(`life-app-base:01c2b71368fb`, 1.9GB). 앱 코드가 컨테이너 안에서 `ctx.http`(example.com 200)와 `ctx.browser`(Chromium)
둘 다 돌고, `ctx.store`는 life API를 거쳐 DB에(검사는 life 쪽 spec), `ctx.notify`는 life가 보냄, 계정 없음, 시험 실행은
기록이 메모리. 컨테이너 안: uid 1000, `/app`에는 src(읽기 전용)·files·state만, life 홈 없음. 실행 한 번 5초(브라우저 포함).
고친 것: 답 줄 표시 `\x1e`를 `splitlines()`가 줄바꿈으로 봐서 답을 못 읽음 → `split("\n")`(시험 추가).

## 부록 2. 스파이크 결과 (D1에서 채움)

12-11 확인한 것(로그인 없이, 실제 Docker Desktop):
- `life-dev` 이미지(app-base + git·ripgrep + `claude-agent-sdk` 0.2.190, CLI는 SDK에 들어 있음)가 uid 1000으로 돈다.
  `drive.py`가 SDK로 Claude Code를 띄우고 세션 id를 받는다.
- `setting_sources=["user","project"]`면 마운트한 `~/.claude/skills/life-app`이 스킬 목록에 올라온다(init 메시지의 skills).
- 세션 기록이 마운트한 `~/.claude/projects`, `sessions`에 남는다 → 다음 컨테이너가 같은 cwd(`/work/app`)로 resume할 수 있는 자리.
- 로그인이 없으면 마지막 줄 `end`의 error가 "Not logged in · Please run /login"로 깔끔하게 끝난다.
- SDK 메시지 필드: ResultMessage(session_id, total_cost_usd, num_turns, is_error, result), PermissionResultDeny(message,
  interrupt), SystemMessage(subtype "init", data.session_id·skills).

설계에서 바꾼 것:
- 제품 레포를 `/work/life`로 마운트하지 않는다. 대신 life가 턴마다 `~/.claude`에 CLAUDE.md와 `skills/life-app/`
  (SKILL.md + 옛 빌더 프롬프트에서 뽑은 spec.md·screen.md + toolkit.md)을 써 둔다. 규칙의 출처는 하나로 남고, 컨테이너는
  life 코드를 못 본다.
- 앱 파일은 초안 폴더(`<life home>/dev/drafts/<이름>`) → `/work/app`. "이대로 만들기"를 누르면 그때 앱 폴더(src/)로 커밋.
- 계획 카드 JSON 블록은 `{spec, features, shared}`. spec은 앱 설계도 규칙 그대로(life가 검사).
- 컨테이너 안 시험 도구: `python -m life_app.trial <함수>`(기록은 메모리, 알림은 모으기, AI·계정 없음).

못 한 것(사용자 확인 필요): 진짜 로그인으로 한 번 돌리기. Claude 키를 컨테이너에 넘기는 실행을 자동 검사가 막았다
(비밀 값 규칙). 사용자가 허락하거나 `claude setup-token`으로 `secrets/claude-code.token`을 만들어 주면: 질문 가로채기,
계획 가로채기, 컨테이너를 바꾼 resume, CLAUDE.md 읽기를 실제로 확인하고 D6(경매 앱)을 돈다.

## 부록 3. 진행 기록

- 12-10 밤: 문서 작성. A0 완료 상태(32a4911).
- 12-11: C 끝(1aa55a5). D: 엔진·채팅 연결·스킬·문서·옛 빌더로 떨어지기(`app_builder = auto`: 로그인·Docker·이미지가 있으면
  Claude Code, 없으면 옛 빌더). E: 멈춘 작업 스스로 고치기, 되돌리기가 코드까지(git), 옛 앱은 고칠 때 src/로(C에서 이미).
  남은 것: D1의 진짜 로그인 확인과 D6 실전(사용자 허락 필요, 부록 2).
