# Starts Director and keeps it running. Director asks for a restart with exit code 75 (after the guided setup
# changed its settings, for example); then it is started again without opening a second browser tab.
#
#   start.bat                 start and open the browser
#   start.bat --no-browser    start without opening the browser
$ErrorActionPreference = 'Stop'
$app = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $app
$python = Join-Path $app '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) {
    Write-Host 'Director is not installed yet. Running the installer first...'
    & (Join-Path $app 'install.ps1') -NoStart
    if (-not (Test-Path $python)) { exit 1 }
}
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'
$extra = @($args)
while ($true) {
    & $python (Join-Path $app 'server\main.py') @extra
    if ($LASTEXITCODE -ne 75) { exit $LASTEXITCODE }
    Write-Host 'Director is restarting with its new settings...'
    if ($extra -notcontains '--no-browser') { $extra += '--no-browser' }
    Start-Sleep -Seconds 1
}
