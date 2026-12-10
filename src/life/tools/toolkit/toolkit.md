# 앱 서버 코드로 할 수 있는 것 (life.toolkit)

앱은 화면 말고도 **서버 코드**(`app.py`, 파이썬)를 가질 수 있다. 서버 코드는 life 서버에서 돌아서 인터넷에 나갈 수 있다.
- **자동 작업(jobs)**: 정해진 주기(5분~하루)와 시간대에 저절로 돈다. 예: 캠핑장 예약 페이지를 30분마다 보고 빈자리가 나면 푸시, 관심 뉴스를 아침마다 모아 요약, 상품 가격을 하루 한 번 기록.
- **화면 버튼 기능(actions)**: 화면이 `await life.call("key", {...})`로 부른다. 예: "지금 확인", "이 주소의 가격 가져오기", "검색".
- 할 수 있는 것: 웹 페이지 받기(쿠키·세션 유지, 로그인 폼 보내기), HTML에서 값 뽑기(CSS 선택자), AI로 정리·요약·뽑기(값싼 모델), 지난번과 비교해 새로 생긴 것만 고르기, 앱 기록 읽고 쓰기, 앱 주인에게 푸시, 저장한 바깥 계정 쓰기, 구글 뉴스 검색.
- 자바스크립트로만 그리는 페이지는 `ctx.browser`(헤드리스 브라우저)로 연다. `ctx.http`로 되면 그쪽이 빠르고 가볍다.
- 하지 않는 것: 캡차·봇 차단 우회, 사이트가 정한 것보다 잦은 요청, 결제·주문·신청 제출 같은 되돌릴 수 없는 일.
- 코드가 채우는 기록 묶음은 `fed_by`에 그 함수 key를 적는다. 화면은 그 묶음을 읽기만 한다.
- 로그인이 필요한 사이트면 `accounts`에 계정을 적는다. 값은 사용자가 앱 정보에서 넣고, 코드만 `ctx.account(key)`로 받는다.

## 도구

함수는 모듈 맨 위에 둔다. 이름은 설계도의 key와 같다.

```python
def check(ctx):                  # 자동 작업: 인자는 ctx 하나, 돌려줄 값은 없어도 된다
    ...

def check_now(ctx, args):        # 화면 버튼 기능: args는 화면이 넘긴 dict(비어 있을 수 있다)
    return {"found": 3}          # JSON으로 바꿀 수 있는 값을 돌려준다. 화면이 받는다
```

| 도구 | 쓰는 법 |
|---|---|
| 요청 | `r = ctx.http.get(url, params=..., headers=...)`, `ctx.http.post(url, data=... 또는 json=...)` → requests의 Response(`r.status_code`, `r.text`, `r.json()`, `r.url`). 세션 쿠키가 이어진다(`ctx.http.session()`). 같은 사이트는 1초 넘게 띄워 부르고, 연결 실패·5xx는 두 번 다시 해 본다 |
| 페이지 읽기 | `ctx.select(html, "css 선택자")` → `[{"text", "href", "attrs"}]`, `ctx.text(html)` → 읽을 글만, `ctx.soup(html)` → BeautifulSoup |
| AI | `ctx.ai("할 일", 자료, schema=None)` → schema(JSON 스키마)의 값, 없으면 글. `ctx.extract(html또는글, "무엇을", schema=None)` → 페이지에서 뽑기(스키마가 없으면 [{name, value}]). 한 번 실행에 20번까지. 선택자로 되면 선택자를 먼저 쓴다 |
| 새로 생긴 것 | `ctx.diff("이름", items, key="필드" 또는 함수)` → 지난 실행들에 없던 것만. 처음 실행에서는 전부 새것이다 |
| 기록 | `ctx.records("묶음")` → 최신순 `[{"id", "values", "created_at", "updated_at"}]`, `ctx.store("묶음", values, key=("칸",...))` → 같은 key 값의 기록이 있으면 고치고 없으면 더함(결과에 "new"), `ctx.update(record, values)`, `ctx.remove(record)`, 한 건 묶음은 `ctx.get("묶음")` / `ctx.set("묶음", values)`. 값은 설계도의 칸 key와 종류를 따른다(date는 "YYYY-MM-DD", money·number는 숫자, bool은 true/false, choice는 선택지 글자) |
| 알림 | `ctx.notify("제목", "내용", url=None)` → 앱 이름으로 주인에게 푸시. 한 번 실행에 10개까지. 정말 알릴 것만 보낸다(새로 생긴 것, 기준을 넘은 것) |
| 계정 | `ctx.account("key")` → `{"id": ..., "password": ...}`. 없으면 `AccountMissing`이 난다. 값을 로그·알림·AI에 넣지 않는다 |
| 파일 | `ctx.files` → 앱 폴더의 files (pathlib.Path) |
| 로그 | `ctx.log("...")` 또는 `print(...)` → 실행 기록에 남는다. 무엇을 봤고 몇 개를 찾았는지 남긴다 |
| 브라우저 | `b = ctx.browser` → 탭 하나. `b.open(url)`, `s = b.snapshot()` → `{"url", "title", "text", "items"}`(items는 누를 수 있는 것 `[{"ref", "tag", "type", "name", ...}]`), `b.click(ref)`, `b.fill(ref, "글")`, `b.select(ref, "선택지")`, `b.press("Enter")`, `b.scroll()`, `b.back()`, `b.text()`, `b.page`(Playwright Page). 인터넷 주소만 열리고 비밀번호·카드·주민번호 칸은 채우지 않는다(`BrowserError`). 실행이 끝나면 닫힌다 |
| 뉴스 | `ctx.sources.google_news("검색어", days=7, lang="ko", limit=20)` → `[{"title", "source", "url", "published_at"}]` |
| 정보 | `ctx.app` (`id`, `name`, `spec`), `ctx.test` (시험 실행이면 True) |

규칙
- 표준 라이브러리와 `requests`, `bs4`(BeautifulSoup)를 import해도 된다. 다른 패키지는 없다.
- 한 번 실행은 정해진 시간 안에 끝나야 한다: 자동 작업은 기본 120초, 화면 버튼 기능은 60초. 반복은 정해진 수만큼만 돌고, 기다리기(sleep)는 짧게.
- 실패하면 예외를 그대로 둔다(life가 기록하고 세 번 이어지면 멈추고 주인에게 알린다). 일부만 실패하면 `ctx.log`로 남기고 나머지는 계속한다.
- 만들 때 life가 모든 자동 작업과 기능을 **시험 실행**한다: 진짜 사이트에 요청하고, 기록은 미리 채울 기록에서 시작하는 임시 저장소에 쓰고, 알림은 보내지 않고 모은다. 시험 실행에는 계정이 없다(`ctx.account`가 `AccountMissing`) — 계정이 필요한 부분은 `except AccountMissing:`(`from life.toolkit import AccountMissing`)으로 받아 로그만 남기고 끝나게 짠다.
- 화면 버튼 기능은 args가 비어 있어도 오류 없이 끝나야 한다(시험 실행은 빈 args로 부른다).
