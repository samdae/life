# 배포 절차

life 서버를 이 PC에서 돌리고, Cloudflare 터널과 Access로 휴대폰에서 안전하게 여는 순서입니다.
아래 `life.example.com`, `<tunnel>`, `<team name>` 같은 표시는 모두 자리표시자입니다. 본인 값으로 바꿔서 쓰세요.

이 문서는 절차만 설명합니다. 스크립트와 예시 파일은 아무것도 자동으로 적용하지 않습니다.

## 전체 그림

```
휴대폰 --HTTPS--> Cloudflare (Access 로그인) --터널--> 이 PC 127.0.0.1:8054 (life 서버)
```

- 서버는 `127.0.0.1`에만 열립니다. 바깥에서는 터널로만 들어옵니다.
- 보호 장치가 둘입니다. Cloudflare Access(1차)와 앱 자체의 비밀번호 로그인(2차)입니다.
- DB, 세션 키, 푸시 개인키, 로그는 모두 `%USERPROFILE%\.life`에 있고 저장소 밖입니다.

## 0. 준비

1. `scripts\setup.ps1`로 가상환경을 만들었는지 확인합니다.
2. 이 PC에서 `scripts\life.ps1 init`을 한 번 실행해 폴더와 DB를 만듭니다.
3. 쓸 호스트명을 정합니다. 예: `life.example.com`. 이미 Cloudflare에 올려 둔 도메인의 하위 이름이어야 합니다.

## 1. Cloudflare Access 애플리케이션 만들기

Access를 먼저 만들어 두어야, 호스트명이 열리는 순간부터 로그인이 걸립니다.

1. Cloudflare 대시보드에서 **Zero Trust**로 들어갑니다.
2. **Access > Applications > Add an application > Self-hosted**를 고릅니다.
3. 이름은 `life`, **Application domain**은 `life.example.com`으로 적습니다.
4. 정책(Policy)을 하나 만듭니다. Action은 **Allow**, 대상은 본인 이메일 하나만 넣습니다.
5. 저장한 뒤 애플리케이션 상세 화면에서 **Application Audience (AUD) Tag**를 복사해 둡니다. 3번 단계에서 씁니다.
6. 팀 이름(`<team name>`)도 확인합니다. Zero Trust 설정 화면의 팀 도메인 `<team name>.cloudflareaccess.com`의 앞부분입니다.

## 2. 터널 설정에 ingress 항목 추가

1. 지금 쓰는 cloudflared 설정 파일을 엽니다. 어디에 있는지는 본인이 이미 아는 파일입니다.
2. `ingress:` 목록에서 맨 마지막 catch-all 규칙(`- service: http_status:404` 같은 줄) **바로 앞에** `deploy\tunnel-ingress.example.yml`의 항목을 붙여 넣습니다.

   ```yaml
   - hostname: life.example.com
     service: http://127.0.0.1:8054
     originRequest:
       access:
         required: true
         teamName: <team name>
         audTag:
           - <application audience tag>
   ```

3. `hostname`, `teamName`, `audTag`를 1단계에서 확인한 값으로 바꿉니다.
4. 바꾸기 전에 설정 파일을 복사해 백업해 두면, 문제가 생겼을 때 되돌리기 쉽습니다.

`access.required: true`는 터널이 Access를 거치지 않은 요청을 서버까지 보내지 않게 하는 설정입니다. 꼭 켜 두세요.

## 3. DNS 연결

터널 이름을 `<tunnel>`이라고 할 때, 이 PC에서 한 번 실행합니다.

```powershell
cloudflared tunnel route dns <tunnel> life.example.com
```

CNAME 레코드가 자동으로 만들어집니다. 대시보드의 DNS 화면에서 직접 만들어도 됩니다.

## 4. 터널 다시 시작

설정 파일을 바꾼 뒤에는 터널을 다시 시작해야 반영됩니다. 터널을 예약 작업이나 서비스로 돌리고 있다면 그 작업을 중지했다가 다시 시작하세요. 터널 프로세스를 직접 돌리고 있다면 종료한 뒤 평소 방식대로 다시 실행합니다.

## 5. `life.toml` 설정

`%USERPROFILE%\.life\life.toml` 파일을 만들거나 열어 아래 줄을 넣습니다.

```toml
public_url = "https://life.example.com"
```

- `public_url`이 `https`로 시작하면 로그인 쿠키에 `Secure`가 붙습니다.
- 푸시 알림을 보낼 때 VAPID 발신자 표시로도 쓰입니다.
- 포트를 바꾸고 싶으면 `port = 8054` 줄을 추가합니다. 바꾸면 2단계의 `service` 주소도 같이 바꿔야 합니다.
- 2단계에서 `access.required: true`로 Access를 걸었다면 `behind_access = 1`도 넣을 수 있습니다. 그러면 Access가 1차 관문이 되어
  앱 비밀번호는 4자 이상이면 됩니다. Access 토큰 없이 터널로 들어온 요청은 짧은 비밀번호로 로그인하지 못합니다.

## 6. 비밀번호 정하기

```powershell
scripts\life.ps1 set-password
```

비밀번호를 두 번 입력합니다. 화면에 보이지 않고, 10자 이상이어야 합니다(`behind_access = 1`이면 4자 이상). 비밀번호를 정하기 전에는 모든 화면이 "비밀번호를 먼저 정해 주세요" 안내만 보여줍니다.
PC에서만 쓰면서 10자보다 짧은 비밀번호를 정해 두었다면, `behind_access = 1`이 아닌 한 여기서 반드시 바꿔야 합니다. 그대로 두면 바깥에서 들어오는 로그인이 막힙니다.
다시 실행하면 비밀번호가 바뀌고, 이미 로그인한 기기는 모두 로그아웃됩니다.

## 7. 서버와 매일 실행 등록

먼저 아무것도 바꾸지 않고 무엇을 할지 미리 봅니다.

```powershell
scripts\register-tasks.ps1
```

내용이 맞으면 `-Apply`를 붙여 실제로 등록합니다.

```powershell
scripts\register-tasks.ps1 -Apply
```

- **Life Server**: 로그온할 때 서버를 시작합니다. 서버가 멈추면 작업 스케줄러가 1분 간격으로 최대 3번 다시 시작합니다.
- **Life Collect**: 평일(월~금) 새벽 03:00에 새 자료를 모으고 읽습니다(`life run-daily --steps collect,parse,extract`).
- **Life Judge**: 평일 새벽 05:00에 혜택을 판정하고 브리핑을 만듭니다(`--steps point,match,brief,push`). 3시 작업이 아직 돌고 있으면 끝날 때까지 2시간까지 기다립니다.
- 주말에도 돌리려면 `-EveryDay`를, 다른 시각은 `-CollectTime 02:00 -JudgeTime 04:00`처럼 붙입니다. 그 시각에 PC가 꺼져 있었다면 다음에 켜질 때 실행합니다. 새벽에 도는 이유: 모델 호출은 한 번에 하나라서 판정이 낮에 돌면 채팅이 기다립니다. 아침 알림은 서버가 8시에 보냅니다. 예전의 **Life Daily**(한 번에 다 하던 작업)는 등록할 때 지웁니다.

매일 실행은 직접 돌리고 서버만 자동으로 띄우려면 `-ServerOnly`를 붙입니다. 그러면 **Life Server**만 등록합니다.

```powershell
scripts\register-tasks.ps1 -ServerOnly -Apply
```

서버는 그대로 두고 새벽 작업 둘(**Life Collect**, **Life Judge**)만 등록하거나 바꾸려면 `-DailyOnly`를 붙입니다.

```powershell
scripts\register-tasks.ps1 -DailyOnly -Apply
```

로그는 `%USERPROFILE%\.life\logs`에 쌓입니다. `server.log`(서버), `daily.log`(매일 실행), `life.log`(앱 공통)입니다.

바로 시작해 보려면 등록한 작업을 작업 스케줄러에서 직접 실행하거나, 아래처럼 한 번 띄웁니다.

```powershell
scripts\start-server.ps1
```

## 8. 확인

1. 이 PC에서 `http://127.0.0.1:8054/healthz`를 열면 `{"ok":true}`가 보여야 합니다.
2. 휴대폰에서 `https://life.example.com`을 엽니다. Cloudflare Access 로그인 화면이 먼저 나오고, 통과하면 life 로그인 화면이 나옵니다.
3. 로그인한 뒤 **프로필**을 채웁니다.
4. **설정 > 지금 실행**으로 한 번 돌려 보고, 브리핑이 만들어지는지 봅니다.

## 9. 알림과 홈 화면 추가

- Android 크롬: 메뉴에서 **홈 화면에 추가**를 하면 앱처럼 열립니다. **설정 > 알림 켜기**를 누르고 권한을 허용하세요.
- 아이폰: Safari에서 **공유 > 홈 화면에 추가**를 한 뒤, 홈 화면의 아이콘으로 앱을 열어야 알림을 켤 수 있습니다. (일반 Safari 탭에서는 켤 수 없습니다.)
- **설정 > 테스트 보내기**로 알림이 오는지 확인합니다. 이 PC에서는 `scripts\life.ps1 push-test`로도 보낼 수 있습니다.
- 알림에는 건수만 들어갑니다. 정책 내용이나 개인 정보는 알림에 실리지 않습니다.
- 알림이 오지 않으면 구독이 만료된 것일 수 있습니다. 앱을 열면 자동으로 다시 구독하고, 안 되면 알림을 껐다 켜세요.

## 문제 해결

| 증상 | 확인할 것 |
|---|---|
| 호스트명이 열리지 않음 | 3단계 DNS, 4단계 터널 재시작, 서버가 떠 있는지(`/healthz`) |
| Access 로그인 뒤 오류 | 2단계 `audTag`, `teamName` 값 |
| "비밀번호를 먼저 정해 주세요" | 6단계 |
| 로그인이 계속 실패 | 한 주소에서 15분 안에 5번 틀리면 15분 동안 잠깁니다. 잠시 뒤 다시 시도하세요 |
| 로그인 직후 다시 로그인 화면 | `public_url`을 `https`로 썼는데 `http`로 접속한 경우입니다. 주소를 확인하세요 |
| 서버가 시작되지 않음 | `%USERPROFILE%\.life\logs\server.log` |
| 포트 8054를 이미 쓰는 프로그램이 있음 | `life.toml`의 `port`와 2단계 `service` 주소를 같이 바꾸세요 |
