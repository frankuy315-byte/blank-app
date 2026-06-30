# Reddit Story Forge — launch Streamlit from project .venv only
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

$VenvPython = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $VenvPython)) {
    Write-Host "Missing .venv. Create it first:" -ForegroundColor Red
    Write-Host "  py -3.11 -m venv .venv"
    Write-Host "  .\.venv\Scripts\Activate.ps1"
    Write-Host "  pip install -r requirements.txt"
    exit 1
}

& $VenvPython env_check.py
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "Starting Reddit Story Forge..." -ForegroundColor Cyan
& $VenvPython -m streamlit run reddit_story_forge_streamlit.py
