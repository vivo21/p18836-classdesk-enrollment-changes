$ErrorActionPreference = "Stop"
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$python = if (Test-Path (Join-Path $root ".venv\Scripts\python.exe")) {
    Join-Path $root ".venv\Scripts\python.exe"
} else {
    "python"
}
Push-Location $root
try {
    & $python (Join-Path $root "verifier\run.py") @args
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
