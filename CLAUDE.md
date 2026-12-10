# life

가족이 쓰는 개인비서 웹앱(PWA). FastAPI + sqlite, 화면은 React(빌드해서 커밋), 로컬 PC에서 돈다.
무엇을 만드는지는 [docs/PRODUCT.md](docs/PRODUCT.md), 규칙은 [docs/impl/00-ground-rules.md](docs/impl/00-ground-rules.md).

## 지도

```
src/life/
  boot.py  cli.py            조립: 모든 구획을 불러 웹 앱·명령을 만든다 (유일하게 전부를 아는 곳)
  core/                      바닥: 모두가 쓰고, 위를 모른다
    config  db/  llm/  web/(껍데기·base.html·app.js, ui/=React 화면 틀)  auth  push  family  profile/
    registry(등록부)  actions(기능 목록)  report(보고 모양)  events  context(Ctx)
  tools/                     비서의 도구
    ui/(부품 모음)  toolkit/(앱 서버 코드 도구)  appkit/(앱 규격: 설계도·기록·화면·코드·마무리)
  apps/                      비서가 하는 일. 서로 모른다
    benefits/(정부 혜택)  stocks/(주식칼럼)
  assistant/                 비서 = 마스터. 앱은 등록부로만 본다
    briefing/(홈·브리핑·아침 푸시)  chat/(채팅·물어보기)  builder/(앱 빌더)  suggest/(먼저 말 걸기)
    profile/  family/  settings/
  boot.tsx                   React 묶음의 입구: 모든 구획의 ui/*.page.tsx·*.section.tsx·*.frame.tsx를 싣는다
tests/                       src/life와 같은 모양. 공용 준비물은 tests/support (RenderingClient: 화면을 Chromium으로 그림)
docs/impl/NN-<구획>.md       구획마다 챕터 하나 (목차: docs/IMPLEMENTATION.md)
```

- **import는 아래로만**: assistant → apps → tools → core → `life_app`(앱 SDK, `src/life_app`: life를 import하지 않음,
  앱 컨테이너 안에서 돈다). 앱끼리는 서로 import하지 않는다(파이썬도, ts도).
  `tests/test_layers.py`가 검사한다.
- **구획의 문은 `routes.py`**: 경로와, 등록부·기능 목록에 올리는 것 전부. `boot.py`는 이 파일만 부른다.
- **화면·정적 파일·프롬프트는 이름으로 찾는다**(구획 폴더 어디에 있든). 이름이 겹치면 오류.
- **모든 기능은 채팅으로도**: 버튼이 하는 일은 `actions.py`에 함수로 한 번 쓰고, 화면과 채팅이 같이 부른다.
- **앱은 그리지 않고 보고한다**: 홈·브리핑·푸시에 나올 것은 `report.py`가 데이터로 내고 비서가 그린다.
- **화면은 React**: 구획의 `ui/<x>.page.tsx`에 `definePage(이름, 컴포넌트)`, 서버는 `server.page(request, 이름, data)`.
  data에는 화면이 그리는 것만. 서버 부르기는 `api`/`act`, 바뀐 뒤엔 `refresh()`, 이동은 `go()`(`core/web/ui/life.ts`).
  `location.reload()`·`fetch`·인라인 스크립트는 쓰지 않는다. 고친 뒤 `npm run build`(결과 `static/life-react.js`도 커밋).

## 일하는 순서

1. `docs/impl/00-ground-rules.md`와 고칠 구획의 챕터만 읽는다.
2. 그 구획 폴더 안에서 고친다. 다른 구획이 필요하면 등록부·기능 목록·이벤트로.
3. 챕터 문서를 같은 변경에서 맞춘다. 사용자에게 보이는 글은 한국어, 코드·주석은 영어.
4. 시험: `python scripts/partest.py -n 10` (전체, 2분쯤). 전체가 통과해야 끝.
   파이썬은 `%USERPROFILE%\.life\venv\Scripts\python.exe` (pip 없음), `PYTHONPATH=src`.

## 하지 말 것

- 실제 데이터(`%USERPROFILE%\.life`)에 시험 데이터를 쓰지 않는다. 시험·확인은 따로 만든 `LIFE_HOME`으로.
- 비밀 값(`<life home>\secrets\`, 인증 파일, 비밀번호)을 읽거나 출력하거나 문서·로그·프롬프트에 넣지 않는다.
- 페이지·API 주소, `/static/<이름>`, DB 파일·테이블, 명령 이름을 바꾸지 않는다.
- `docs/BUILD_PROMPT.md`는 사용자가 요청할 때만 고친다. GANT(TradingAgents) 코드는 건드리지 않는다.
- 예약 작업 등록, Cloudflare 터널, 전역 설치는 사용자에게 먼저 묻는다.
- 실서버는 `main` 체크아웃의 `src`로 돈다. 작업은 가지에서 하고, 배포 순서는 00 챕터 10절을 따른다.
