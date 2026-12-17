# One-command demo: build and start the Docker stack, wait until it answers, print the logins.
# Add -E2E to also run the Playwright smoke test against it (it WRITES to the demo stack).
param([switch]$E2E, [int]$TimeoutSeconds = 900)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Push-Location $root
try {
    docker compose up --build -d
    if ($LASTEXITCODE -ne 0) { throw "docker compose up failed" }

    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    $ready = $false
    Write-Host "Waiting for http://localhost:8080/api/health (first start seeds both cases) ..."
    while ((Get-Date) -lt $deadline) {
        try {
            $r = Invoke-WebRequest -UseBasicParsing -Uri "http://localhost:8080/api/health" -TimeoutSec 5
            if ($r.StatusCode -eq 200) { $ready = $true; break }
        } catch { }
        Start-Sleep -Seconds 5
    }
    if (-not $ready) { docker compose logs --tail 40 api; throw "stack not ready after $TimeoutSeconds s" }

    Write-Host ""
    Write-Host "Saakshya is up: http://localhost:8080" -ForegroundColor Green
    Write-Host "Demo logins (synthetic users):"
    "{0,-18} {1,-10} {2}" -f "username", "role", "password"
    "{0,-18} {1,-10} {2}" -f "asha.analyst", "analyst", "asha-demo-pass"
    "{0,-18} {1,-10} {2}" -f "vikram.reviewer", "reviewer", "vikram-demo-pass"
    "{0,-18} {1,-10} {2}" -f "meera.approver", "approver", "meera-demo-pass"
    "{0,-18} {1,-10} {2}" -f "kabir.approver", "approver", "kabir-demo-pass"
    "{0,-18} {1,-10} {2}" -f "nina.viewer", "viewer", "nina-demo-pass"

    if ($E2E) {
        Push-Location "$root/frontend"
        try {
            $env:E2E_BASE_URL = "http://localhost:8080"
            npm run e2e
            if ($LASTEXITCODE -ne 0) { throw "e2e failed" }
        } finally { Pop-Location }
    }
} finally { Pop-Location }
