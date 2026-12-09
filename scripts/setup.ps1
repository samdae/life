# Creates the virtual environment outside the repository (the repository lives in OneDrive)
# and installs requirements-dev.txt into it. Safe to run again.
#
# The home is %USERPROFILE%\.life, not under AppData: packaged apps (the Claude desktop app, the
# Microsoft Store Python) each get a private copy of AppData, so other processes would not see it.
# The Microsoft Store Python cannot be used for the venv: it runs in its own app container. This
# script picks a regular install (python.org) through the py launcher. Set LIFE_PYTHON to override.
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$venv = if ($env:LIFE_VENV) { $env:LIFE_VENV } else { Join-Path $env:USERPROFILE '.life\venv' }
$py = Join-Path $venv 'Scripts\python.exe'

function Test-IsVenv([string]$python) {
    & $python -c "import sys; raise SystemExit(0 if sys.prefix != sys.base_prefix else 1)"
    return ($LASTEXITCODE -eq 0)
}

function Find-BasePython {
    $candidates = @()
    if ($env:LIFE_PYTHON) { $candidates += $env:LIFE_PYTHON }
    if (Get-Command py -ErrorAction SilentlyContinue) {
        $found = & py -3.12 -c "import sys; print(sys.executable)"
        if ($LASTEXITCODE -eq 0 -and $found) { $candidates += ([string]$found).Trim() }
    }
    foreach ($candidate in $candidates) {
        if ((Test-Path -LiteralPath $candidate) -and ($candidate -notmatch '\\WindowsApps\\')) {
            return $candidate
        }
    }
    return $null
}

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    [Console]::Error.WriteLine('uv not found. Install uv first: https://docs.astral.sh/uv/')
    exit 1
}

if ((Test-Path -LiteralPath $py) -and -not (Test-IsVenv $py)) {
    [Console]::Error.WriteLine("Broken venv at $venv (its Python does not see the venv). Delete that folder and run this script again.")
    exit 1
}

if (-not (Test-Path -LiteralPath $py)) {
    $base = Find-BasePython
    if (-not $base) {
        [Console]::Error.WriteLine('No usable Python 3.12 found. Install Python 3.12 from python.org (not the Microsoft Store) or set LIFE_PYTHON to a python.exe.')
        exit 1
    }
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $venv) | Out-Null
    Write-Host "Creating venv: $venv (base: $base)"
    & uv venv --python $base $venv
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    if (-not (Test-IsVenv $py)) {
        [Console]::Error.WriteLine("The new venv at $venv is not recognized by its own Python. Use a python.org install.")
        exit 1
    }
}

Write-Host 'Installing requirements-dev.txt'
& uv pip install --python $py -r (Join-Path $repo 'requirements-dev.txt')
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Write-Host 'Done. Next: scripts\life.ps1 init'
exit 0
