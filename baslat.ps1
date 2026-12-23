# Kişisel Asistan'ı başlatır: Ollama, arka uç (8010) ve arayüz (3010).
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$backend = Join-Path $root "backend"
$frontend = Join-Path $root "frontend"
$logs = Join-Path $env:TEMP "kisisel-asistan"
New-Item -ItemType Directory -Force $logs | Out-Null

function Test-Url($url) {
    try { Invoke-RestMethod -Uri $url -TimeoutSec 4 -UseBasicParsing } catch { $null }
}
function Wait-Until($message, $seconds, [scriptblock]$check) {
    Write-Host "$message " -NoNewline
    for ($i = 0; $i -lt $seconds; $i++) {
        if (& $check) { Write-Host " tamam" -ForegroundColor Green; return $true }
        Write-Host "." -NoNewline
        Start-Sleep -Seconds 1
    }
    Write-Host " zaman aşımı" -ForegroundColor Yellow
    return $false
}

Write-Host "Kişisel Asistan başlatılıyor..." -ForegroundColor Cyan

if (-not (Test-Url "http://127.0.0.1:11434/api/tags")) {
    Start-Process "ollama" -ArgumentList "serve" -WindowStyle Hidden
}
Wait-Until "Ollama" 60 { Test-Url "http://127.0.0.1:11434/api/tags" } | Out-Null

if (-not (Test-Url "http://127.0.0.1:8010/api/health")) {
    Start-Process (Join-Path $backend ".venv\Scripts\python.exe") `
        -ArgumentList "-m uvicorn rag_assistant.main:app --host 127.0.0.1 --port 8010 --no-access-log" `
        -WorkingDirectory $backend -WindowStyle Hidden `
        -RedirectStandardOutput "$logs\backend.log" -RedirectStandardError "$logs\backend-hata.log"
}
if (-not (Wait-Until "Arka uç" 120 { Test-Url "http://127.0.0.1:8010/api/health" })) {
    Write-Host "Arka uç açılamadı. Ayrıntı: $logs\backend-hata.log" -ForegroundColor Red
    exit 1
}

if (-not (Get-NetTCPConnection -LocalPort 3010 -State Listen -ErrorAction SilentlyContinue)) {
    # Derlenmiş arayüz varsa o, yoksa geliştirme sunucusu açılır
    $script = if (Test-Path (Join-Path $frontend ".next\BUILD_ID")) { "start" } else { "dev" }
    Start-Process "cmd.exe" -ArgumentList "/c npm run $script > `"$logs\arayuz.log`" 2>&1" `
        -WorkingDirectory $frontend -WindowStyle Hidden
}
Wait-Until "Arayüz" 90 {
    Get-NetTCPConnection -LocalPort 3010 -State Listen -ErrorAction SilentlyContinue
} | Out-Null

Wait-Until "Belgeler ve modeller belleğe alınıyor (1-2 dakika)" 240 {
    (Test-Url "http://127.0.0.1:8010/api/health").search_ready
} | Out-Null

Start-Process "http://localhost:3010"
Write-Host "Hazır: http://localhost:3010" -ForegroundColor Green
Start-Sleep -Seconds 4
