# Director installer for Windows.
# Creates Director's own Python environment (.venv) in this folder, installs its libraries and starts Director.
# The guided setup in the browser does everything else. Nothing outside this folder is changed.
#
#   powershell -ExecutionPolicy Bypass -File install.ps1            install and start
#   powershell -ExecutionPolicy Bypass -File install.ps1 -NoStart   install only
param([switch]$NoStart)

$ErrorActionPreference = 'Stop'
$app = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $app

function Find-Python {
    # The newest Python 3.11+ on this computer: the py launcher first, then python on PATH.
    $candidates = @()
    if (Get-Command py -ErrorAction SilentlyContinue) {
        foreach ($version in '3.13', '3.12', '3.11', '3.14') { $candidates += , @('py', "-$version") }
        $candidates += , @('py', '-3')
    }
    foreach ($name in 'python', 'python3') {
        if (Get-Command $name -ErrorAction SilentlyContinue) { $candidates += , @($name) }
    }
    foreach ($candidate in $candidates) {
        $exe = $candidate[0]
        $rest = @($candidate | Select-Object -Skip 1)
        try {
            $out = & $exe @rest -c "import sys; print(sys.version_info >= (3, 11), sys.executable, sep='|')" 2>$null
            if ($LASTEXITCODE -eq 0 -and $out -and $out.StartsWith('True|')) { return $out.Substring(5) }
        } catch { }
    }
    return $null
}

Write-Host ''
Write-Host 'Director installer' -ForegroundColor Cyan
Write-Host "Folder: $app"

$venvPython = Join-Path $app '.venv\Scripts\python.exe'
if (-not (Test-Path $venvPython)) {
    Write-Host '[1/3] Looking for Python 3.11 or newer...'
    $python = Find-Python
    if (-not $python) {
        Write-Host 'Python 3.11 or newer was not found.' -ForegroundColor Red
        Write-Host 'Install it from https://www.python.org/downloads/ (tick "Add python.exe to PATH"), then run this installer again.'
        exit 1
    }
    Write-Host "      Using $python"
    Write-Host '[2/3] Creating Director''s own environment (.venv)...'
    & $python -m venv (Join-Path $app '.venv')
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $venvPython)) { Write-Host 'Could not create the environment.' -ForegroundColor Red; exit 1 }
} else {
    Write-Host '[1/3] Director''s environment (.venv) already exists.'
    Write-Host '[2/3] Keeping it.'
}

Write-Host '[3/3] Installing Director''s libraries (a few minutes the first time)...'
& $venvPython -m pip install --disable-pip-version-check --upgrade pip | Out-Null
& $venvPython -m pip install --disable-pip-version-check -r (Join-Path $app 'requirements.txt')
if ($LASTEXITCODE -ne 0) {
    Write-Host 'Installing the libraries failed. Check the internet connection and run this installer again.' -ForegroundColor Red
    exit 1
}

Write-Host ''
Write-Host 'Director is installed.' -ForegroundColor Green
Write-Host 'Start it with start.bat. The first start opens the guided setup in your browser:'
Write-Host 'connect Codex or Claude Code there, and the assistant sets up everything else with you.'
if (-not $NoStart) {
    Write-Host ''
    Write-Host 'Starting Director now...'
    & (Join-Path $app 'start.ps1')
}
