# Runs "python -m life <args>" with the venv Python. The package is not installed;
# PYTHONPATH points at the repository's src folder.
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$venv = if ($env:LIFE_VENV) { $env:LIFE_VENV } else { Join-Path $env:USERPROFILE '.life\venv' }
$py = Join-Path $venv 'Scripts\python.exe'
if (-not (Test-Path -LiteralPath $py)) {
    [Console]::Error.WriteLine("venv not found: $venv. Run scripts\setup.ps1 first.")
    exit 1
}
$env:PYTHONPATH = Join-Path $repo 'src'
$env:PYTHONDONTWRITEBYTECODE = '1'
& $py -X utf8 -m life @args
exit $LASTEXITCODE
