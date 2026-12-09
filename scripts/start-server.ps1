# Starts "life serve" without a console window. The server listens on 127.0.0.1 only.
#   stderr (uvicorn and the app log) -> <LIFE_HOME>\logs\server.log
#   stdout                           -> <LIFE_HOME>\logs\server.out.log
# -Wait keeps this script alive for as long as the server runs (the scheduled task uses it, so that
# Task Scheduler can see the server and restart it). Without -Wait the server is started detached.
param(
    [int]$Port = 0,
    [switch]$Wait
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$lifeHome = if ($env:LIFE_HOME) { $env:LIFE_HOME } else { Join-Path $env:USERPROFILE '.life' }
$venv = if ($env:LIFE_VENV) { $env:LIFE_VENV } else { Join-Path $env:USERPROFILE '.life\venv' }
$py = Join-Path $venv 'Scripts\python.exe'
if (-not (Test-Path -LiteralPath $py)) {
    [Console]::Error.WriteLine("venv not found: $venv. Run scripts\setup.ps1 first.")
    exit 1
}

$logs = Join-Path $lifeHome 'logs'
New-Item -ItemType Directory -Force -Path $logs | Out-Null
$errLog = Join-Path $logs 'server.log'
$outLog = Join-Path $logs 'server.out.log'
$listenPort = if ($Port -gt 0) { $Port } elseif ($env:LIFE_PORT) { [int]$env:LIFE_PORT } else { 8054 }
$busy = Get-NetTCPConnection -LocalPort $listenPort -State Listen -ErrorAction SilentlyContinue
if ($busy) {
    Write-Output "Something already listens on port $listenPort; not starting a second server."
    exit 0
}

foreach ($path in @($errLog, $outLog)) {
    # The files are rewritten on each start, so the log of the previous run is kept as *.old.
    if ((Test-Path -LiteralPath $path) -and ((Get-Item -LiteralPath $path).Length -gt 0)) {
        Move-Item -LiteralPath $path -Destination ($path + '.old') -Force
    }
}

$env:PYTHONPATH = Join-Path $repo 'src'
$env:PYTHONDONTWRITEBYTECODE = '1'
$serveArgs = @('-X', 'utf8', '-m', 'life', 'serve', '--host', '127.0.0.1')
if ($Port -gt 0) { $serveArgs += @('--port', "$Port") }

$started = Start-Process -FilePath $py -ArgumentList $serveArgs -WorkingDirectory $repo `
    -WindowStyle Hidden -RedirectStandardError $errLog -RedirectStandardOutput $outLog -PassThru
if ($Wait) {
    $started.WaitForExit()
    exit $started.ExitCode
}
Write-Output "Started life server (pid $($started.Id)). Log: $errLog"
