# 홈서버로 옮기기

지금 노트북(윈도우)에서 도는 life를 리눅스 홈서버로 옮기는 순서입니다. 옮긴 뒤에도 노트북으로 되돌릴 수 있습니다.
명령의 `life.example.com`, `/srv/life` 같은 값은 자리표시자입니다.

## 0. 무엇이 어디에 있나 (다섯 규칙)

1. **life가 기억하는 것은 전부 life 홈 하나에** 있습니다. 노트북은 `%USERPROFILE%\.life`, 홈서버는 `/srv/life/.life`.
   DB(`data/`), 올린 파일, 설정(`life.toml`, `models.json`), 비밀 값(`secrets/`), 앱(`apps/`)이 다 여기 있습니다.
   저장된 값에 기계의 경로가 들어 있지 않아서 폴더째 옮겨도 됩니다 (시험: `tests/core/test_portable.py`).
2. **`life backup` / `life restore`**: 홈 전체를 zip 하나로. 서버가 돌아도 백업할 수 있습니다.
3. **코드는 git에서** 다시 받습니다: 비공개 GitHub 저장소 `samdae/life`의 `main` (`git clone https://github.com/samdae/life.git`,
   2026-12-11부터). 비밀 값과 데이터는 저장소에 없고 life 홈 백업에만 있습니다.
4. **리눅스에서 돕니다**: `Dockerfile.life`, `compose.yaml`. 확인은 `python scripts/linux_check.py --server`.
5. 이 문서.

life 홈 밖에 있는 것 (기계마다 다시 해야 하는 것):

| 무엇 | 노트북 | 홈서버 |
|---|---|---|
| Codex 로그인 | `~/.codex` | `/srv/life/.codex` (다시 로그인) |
| Claude 로그인 | `~/.claude` | `/srv/life/.claude` (다시 로그인) |
| Gemini(Antigravity) 로그인 | `agy` 설치·로그인 | 리눅스 미확인 (아래 위험 1) |
| 주식칼럼의 last30days | `~/.codex/skills/last30days` | `/srv/life/.codex/skills/last30days`에 복사 |
| 터널 인증 | cloudflared 설정 폴더 | `/srv/life-tunnel`에 복사 |
| GANT(TradingAgents) | 노트북 8035 | 따로 (위험 2) |

## 1. 새 기계 준비 (한 번)

- x86_64 리눅스 (Ubuntu 24.04 권장), 메모리 4GB 이상, 디스크 20GB 이상.
- Docker Engine과 compose 플러그인: <https://docs.docker.com/engine/install/>
- 폴더: `sudo mkdir -p /srv/life /srv/life-tunnel && sudo chown 1000:1000 /srv/life`
  (컨테이너 안의 life는 uid 1000으로 돕니다.)
- 코드: 저장소를 받아 둡니다 (예: `~/life`). 그 폴더에 `.env`를 만듭니다.

  ```sh
  LIFE_DATA=/srv/life
  DOCKER_GID=<getent group docker 의 세 번째 값>
  TUNNEL_DIR=/srv/life-tunnel
  ```

- 확인: `python3 scripts/linux_check.py --server` (전체 시험과 서버 이미지. 10분쯤)

## 2. 옮기는 순서

1. **노트북에서 백업** (서버는 켜 둔 채로 됩니다):

   ```powershell
   scripts\life.ps1 backup D:\life-backup.zip
   ```

   zip에는 비밀 값(로그인 키, 세션 키, 푸시 키)이 들어 있습니다. USB나 `scp`로만 옮기고 클라우드 폴더에 두지 마세요.
2. **홈서버로 복사**: `scp D:\life-backup.zip <서버>:~/life-backup.zip`
3. **되살리기** (빈 홈에만 풀립니다):

   ```sh
   cd ~/life
   docker compose build
   docker compose run --rm -v ~/life-backup.zip:/tmp/b.zip:ro life life restore /tmp/b.zip
   ```

   풀기 전에 파일마다 해시, DB마다 무결성과 버전을 확인합니다. 하나라도 틀리면 아무것도 쓰지 않습니다.
   코드가 백업보다 오래되었으면 "코드를 먼저 새로 받으세요"가 나옵니다.
4. **켜기**: `docker compose up -d` → `docker compose ps`가 `healthy`.
5. **다시 로그인** (기계마다 한 번):

   ```sh
   docker compose exec life codex login --device-auth     # 휴대폰·노트북 브라우저에서 코드 입력
   docker compose exec -it life claude                    # 안에서 /login, 끝나면 /exit
   ```

   앱 만들기(Claude Code, 컨테이너 안)는 따로 로그인합니다. 구독으로 쓰려면 `docker compose exec -it life claude setup-token`이
   보여 주는 토큰을 `/srv/life/.life/secrets/claude-code.token` 파일에 넣습니다(없으면 life의 Claude API 키를 씁니다.
   둘 다 없으면 옛 앱 빌더로 만듭니다).

   last30days도 쓰면 노트북의 `~/.codex/skills/last30days` 폴더를 `/srv/life/.codex/skills/`에 복사합니다.
6. **터널 옮기기**: 노트북의 cloudflared를 **먼저 멈춥니다** (같은 터널이 두 곳에서 돌면 요청이 나뉩니다).
   노트북 cloudflared 설정 폴더의 `config.yml`과 인증 JSON을 `/srv/life-tunnel`에 복사하고, `config.yml`에서
   - `credentials-file:`을 `/etc/cloudflared/<터널 id>.json`으로,
   - life 항목의 `service:`를 `http://life:8054`로 바꿉니다 (Access 설정은 그대로).

   TradingAgents 같은 다른 항목이 노트북을 가리키면 그 항목은 이 터널에서 빼거나 노트북에 터널을 따로 둡니다.
   그다음 `docker compose --profile tunnel up -d`.
7. **노트북 서버 끄기**: 작업 스케줄러에서 "Life Server", "Life Collect", "Life Judge"를 사용 안 함으로.
   둘이 같이 돌면 아침 푸시가 두 번 갑니다.
8. **확인**: 휴대폰으로 `life.example.com` 접속 → 로그인 → 채팅 한 번 → 설정의 "푸시 시험".
   `docker compose exec life life status`로 숫자가 노트북과 같은지 봅니다.

## 3. 평소

- **업데이트**: `git pull && docker compose up -d --build`
- **매일 백업** (crontab, 새벽 4시, 14일치):

  ```sh
  0 4 * * * cd ~/life && docker compose exec -T life sh -c 'life backup ~/.life/backups/life-$(date +\%F).zip && find ~/.life/backups -name "life-*.zip" -mtime +14 -delete'
  ```

  `backups/` 폴더는 다음 백업에 들어가지 않습니다. 한 달에 한 번은 기계 밖(USB 등)으로 복사해 두세요.
- **새벽 수집·판단** (노트북의 "Life Collect"·"Life Judge" 예약 작업 대신, 평일, crontab):

  ```sh
  0 3 * * 1-5 cd ~/life && docker compose exec -T life life run-daily --steps collect,parse,extract --wait 60
  0 5 * * 1-5 cd ~/life && docker compose exec -T life life run-daily --steps point,match,brief,push --wait 120
  ```

- **로그**: `docker compose logs -f life`
- **노트북으로 되돌리기**: 홈서버에서 `life backup` → 노트북에서 `scripts\life.ps1 restore <zip> --force`
  (있던 것은 홈 안의 `before-restore-<때>` 폴더로 옮겨집니다) → 터널을 노트북으로 → 노트북 작업 다시 켜기.

## 4. 알려진 위험

1. **Antigravity(Gemini)의 리눅스 지원은 확인하지 않았습니다.** 안 되면 설정 > 모델에서 Gemini를 빼면 GPT·Claude로
   넘어갑니다 (failover). 로그인 정지 위험 안내도 그대로입니다.
2. **GANT(TradingAgents)는 옮기지 않습니다.** 주식칼럼 앱은 `life.toml`의 `gant_url`로 GANT를 읽습니다.
   GANT가 노트북에 남으면 홈서버에서 닿는 주소로 바꾸거나, 닿지 않으면 칼럼 부분만 비고 티커 동향은 그대로 돕니다.
3. **ARM(라즈베리파이 등)은 시험하지 않았습니다.** 이미지(파이썬, Chromium, Codex·Claude CLI)는 arm64도 있지만
   `scripts/linux_check.py`를 그 기계에서 먼저 돌려 보세요.
4. **docker 소켓**은 life 컨테이너에만 줍니다 (앱 컨테이너를 life가 띄우기 때문). 소켓을 가진 컨테이너는 기계 전체를
   다룰 수 있으니, life를 바깥에 열 때는 지금처럼 Access + 비밀번호 두 겹을 유지합니다.
5. 윈도우 전용 기능: 작업 스케줄러 스크립트(`scripts\*.ps1`)는 리눅스에서 쓰지 않습니다. 새벽 수집·판단은 위 3절의
   crontab 두 줄이 대신합니다.
