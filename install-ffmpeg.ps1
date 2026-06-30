# Install FFmpeg (Gyan.FFmpeg.Essentials) via winget and refresh PATH
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

function Refresh-Path {
    $machinePath = [Environment]::GetEnvironmentVariable("Path", "Machine")
    $userPath = [Environment]::GetEnvironmentVariable("Path", "User")
    if ($machinePath -and $userPath) {
        $env:Path = "$machinePath;$userPath"
    } elseif ($machinePath) {
        $env:Path = $machinePath
    } elseif ($userPath) {
        $env:Path = $userPath
    }
    Write-Host "PATH refreshed for this session." -ForegroundColor Green
}

function Test-Ffmpeg {
    $cmd = Get-Command ffmpeg -ErrorAction SilentlyContinue
    if ($cmd) {
        Write-Host "ffmpeg: $($cmd.Source)" -ForegroundColor Green
        & ffmpeg -version | Select-Object -First 1
        return $true
    }
    return $false
}

Write-Host "=== Reddit Story Forge — FFmpeg installer ===" -ForegroundColor Cyan

if (Test-Ffmpeg) {
    Write-Host "FFmpeg already available." -ForegroundColor Green
    exit 0
}

$winget = Get-Command winget -ErrorAction SilentlyContinue
if (-not $winget) {
    Write-Host "winget not found. Install App Installer from the Microsoft Store." -ForegroundColor Red
    exit 1
}

Write-Host "Installing Gyan.FFmpeg.Essentials via winget..." -ForegroundColor Yellow
& winget install --id Gyan.FFmpeg.Essentials -e --accept-source-agreements --accept-package-agreements

Refresh-Path

if (-not (Test-Ffmpeg)) {
    $links = Join-Path $env:LOCALAPPDATA "Microsoft\WinGet\Links"
    if (Test-Path $links) {
        $env:Path = "$links;$env:Path"
        Write-Host "Added WinGet Links to PATH: $links" -ForegroundColor Yellow
    }
}

if (Test-Ffmpeg) {
    Write-Host "FFmpeg verified successfully." -ForegroundColor Green
    exit 0
}

Write-Host "FFmpeg install finished but binary not found. Open a new PowerShell window and run:" -ForegroundColor Red
Write-Host "  ffmpeg -version"
exit 1
