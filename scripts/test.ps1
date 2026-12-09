# Runs pytest with the venv Python from the repository root. Extra arguments go to pytest.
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
Set-Location -LiteralPath $repo
& $py -X utf8 -m pytest @args
exit $LASTEXITCODE
