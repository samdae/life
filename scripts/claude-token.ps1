# Saves a Claude subscription token for app making (docs/impl/42-assistant-builder.md section 10).
# Runs `claude setup-token` (the browser sign-in is the member's own), then asks for the token it printed
# with the input hidden and writes it to <life home>\secrets\claude-code.token. The token is never echoed,
# logged or passed on the command line. life reads the file at every app-making turn: no restart.
#
#   pwsh -NoProfile -ExecutionPolicy Bypass -File scripts\claude-token.ps1 [-LifeHome <folder>]
param(
    [string]$LifeHome = $(if ($env:LIFE_HOME) { $env:LIFE_HOME } else { Join-Path $env:USERPROFILE '.life' })
)
$ErrorActionPreference = 'Stop'
$secrets = Join-Path $LifeHome 'secrets'
$target = Join-Path $secrets 'claude-code.token'

if (-not (Get-Command claude -ErrorAction SilentlyContinue)) {
    Write-Host 'claude 명령이 없어요. Claude Code를 먼저 설치해 주세요.'
    exit 1
}

Write-Host ''
Write-Host '1) 브라우저가 열리면 Claude 구독 계정으로 로그인하고 허용(Authorize)을 눌러 주세요.' -ForegroundColor Cyan
Write-Host '   (브라우저에 코드가 나오면 그 코드를 아래 창에 붙여넣으세요.)'
Write-Host ''
claude setup-token
Write-Host ''
Write-Host '2) 위에 나온 토큰(sk-ant-oat로 시작하는 긴 글자)을 복사해 붙여넣고 Enter를 눌러 주세요.' -ForegroundColor Cyan
Write-Host '   입력한 글자는 화면에 보이지 않아요.'
$secure = Read-Host -AsSecureString '토큰'
$token = ([System.Net.NetworkCredential]::new('', $secure).Password -replace '\s', '')
if (-not $token.StartsWith('sk-ant-oat')) {
    Write-Host '구독 토큰 모양(sk-ant-oat...)이 아니에요. 저장하지 않았어요. 다시 실행해 주세요.' -ForegroundColor Yellow
    exit 1
}
New-Item -ItemType Directory -Force $secrets | Out-Null
[System.IO.File]::WriteAllText($target, $token, [System.Text.UTF8Encoding]::new($false))
$token = $null
Write-Host ''
Write-Host "저장했어요: $target" -ForegroundColor Green
Write-Host '다음 앱 만들기 요청부터 구독으로 돌아요. 이 창은 닫아도 돼요.'
