# Local CI: the same steps as .github/workflows/ci.yml. Stops at the first failure.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot

function Invoke-Step([string]$name, [scriptblock]$cmd) {
    Write-Host "==> $name"
    & $cmd
    if ($LASTEXITCODE -ne 0) { Write-Host "FAILED: $name (exit $LASTEXITCODE)" -ForegroundColor Red; exit $LASTEXITCODE }
}

# SAAKSHYA_STORAGE_DIR must be unset so the tests build their own fresh DBs.
Remove-Item Env:SAAKSHYA_STORAGE_DIR -ErrorAction SilentlyContinue

Push-Location "$root/backend"
try {
    Invoke-Step "backend: ruff"   { python -m uv run ruff check . ../scripts }
    Invoke-Step "backend: pytest" { python -m uv run pytest -q }
} finally { Pop-Location }

Push-Location "$root/frontend"
try {
    Invoke-Step "frontend: npm ci"    { npm ci }
    Invoke-Step "frontend: lint"      { npm run lint }
    Invoke-Step "frontend: test"      { npm test -- --run }
    Invoke-Step "frontend: build"     { npm run build }
} finally { Pop-Location }

Write-Host "CI OK" -ForegroundColor Green
exit 0
