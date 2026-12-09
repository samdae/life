# Runs "life run-daily" and appends its output to <LIFE_HOME>\logs\daily.log.
# Extra arguments are passed on, for example:  scripts\run-daily.ps1 --steps brief,push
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
$log = Join-Path $logs 'daily.log'
if ((Test-Path -LiteralPath $log) -and ((Get-Item -LiteralPath $log).Length -gt 5MB)) {
    Move-Item -LiteralPath $log -Destination ($log + '.old') -Force
}

$env:PYTHONPATH = Join-Path $repo 'src'
$env:PYTHONDONTWRITEBYTECODE = '1'
$runArgs = @('-X', 'utf8', '-m', 'life', 'run-daily') + $args

# Redirect to temporary files (raw UTF-8 bytes from Python), then append to the log as UTF-8.
$tmpOut = [System.IO.Path]::GetTempFileName()
$tmpErr = [System.IO.Path]::GetTempFileName()
$utf8 = New-Object System.Text.UTF8Encoding($false)
try {
    $stamp = (Get-Date).ToString('yyyy-MM-dd HH:mm:ss')
    $what = if ($args.Count) { " $($args -join ' ')" } else { '' }
    [System.IO.File]::AppendAllText($log, "=== $stamp run-daily start$what ===`r`n", $utf8)
    $proc = Start-Process -FilePath $py -ArgumentList $runArgs -WorkingDirectory $repo `
        -WindowStyle Hidden -RedirectStandardOutput $tmpOut -RedirectStandardError $tmpErr `
        -PassThru -Wait
    $code = $proc.ExitCode
    foreach ($tmp in @($tmpOut, $tmpErr)) {
        $text = [System.IO.File]::ReadAllText($tmp, $utf8)
        if ($text.Length -gt 0) { [System.IO.File]::AppendAllText($log, $text, $utf8) }
    }
    $stamp = (Get-Date).ToString('yyyy-MM-dd HH:mm:ss')
    [System.IO.File]::AppendAllText($log, "=== $stamp run-daily end (exit $code) ===`r`n", $utf8)
}
finally {
    Remove-Item -LiteralPath $tmpOut, $tmpErr -Force -ErrorAction SilentlyContinue
}
exit $code
