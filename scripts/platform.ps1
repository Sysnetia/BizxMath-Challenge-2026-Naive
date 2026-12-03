param(
    [Parameter(Position=0)] [string]$Action = "start",
    [Parameter(ValueFromRemainingArguments=$true)] [string[]]$Options
)
$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
$localPython = Join-Path $projectRoot ".venv/Scripts/python.exe"
$pythonBin = $env:BIZMATH_PYTHON
if (-not $pythonBin) {
    $pythonBin = if (Test-Path -LiteralPath $localPython) { $localPython } else { "python" }
}
Push-Location -LiteralPath $projectRoot
try {
    if ($Action -in @("firewall-check","firewall-update")) {
        $operation = if ($Action -eq "firewall-update") { "update" } else { "check" }
        & $pythonBin (Join-Path $PSScriptRoot "operator_ip.py") $operation
        exit $LASTEXITCODE
    }
    if ($Action -eq "start") {
        $pythonArgs = @()
        if (!(Get-Command $pythonBin -ErrorAction SilentlyContinue) -and !$env:BIZMATH_PYTHON -and (Get-Command py.exe -ErrorAction SilentlyContinue)) {
            $pythonBin = "py.exe"
            $pythonArgs = @("-3.12")
        }
        if (!(Get-Command $pythonBin -ErrorAction SilentlyContinue)) {
            throw "Install Python 3.12 for Windows, then run BIZMATH.bat again."
        }
        & $pythonBin @pythonArgs -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)"
        if ($LASTEXITCODE -ne 0) { throw "Install Python 3.12 or set BIZMATH_PYTHON to its executable." }
        & $pythonBin @pythonArgs -c "import importlib.util as u, sys; sys.exit(0 if all(u.find_spec(m) for m in ('fastapi','uvicorn','httpx','pypdf')) else 1)"
        if ($LASTEXITCODE -ne 0) {
            if ($env:BIZMATH_PYTHON) {
                throw "Install requirements-platform.txt in the Python environment selected by BIZMATH_PYTHON."
            }
            if (!(Test-Path -LiteralPath $localPython)) {
                & $pythonBin @pythonArgs -m venv (Join-Path $projectRoot ".venv")
                if ($LASTEXITCODE -ne 0) { throw "Could not create .venv in this checkout." }
            }
            & $localPython -m pip install --disable-pip-version-check -r (Join-Path $projectRoot "requirements-platform.txt")
            if ($LASTEXITCODE -ne 0) { throw "Could not install requirements-platform.txt. Check package access, then run BIZMATH.bat again." }
            $pythonBin = $localPython
            $pythonArgs = @()
        }
    } else {
        $pythonArgs = @()
    }
    if ($Action -eq "start" -and $Options -notcontains "research" -and $Options -notcontains "offline" -and ($Options -notcontains "--design" -or $Options -contains "postgres") -and !$env:BIZMATH_POSTGRES_READ_DSN) {
        $localReader = Join-Path $env:USERPROFILE ".bizmath/cloud/bizmath-postgres-reader.clixml"
        if (Test-Path -LiteralPath $localReader) {
            . (Join-Path $PSScriptRoot "db_session.ps1") -Roles reader
        }
    }
    if ($Action -eq "start" -and $Options -contains "research" -and !$env:BIZMATH_POSTGRES_TEAM_METADATA_DSN) {
        $privateReader = Join-Path $env:USERPROFILE ".bizmath/cloud/bizmath-postgres-teammetadata.clixml"
        if (Test-Path -LiteralPath $privateReader) {
            try { . (Join-Path $PSScriptRoot "db_session.ps1") -Roles teammetadata }
            catch { Write-Warning "Azure catalog unavailable. Local research remains accessible." }
        }
    }
    if ($Action -in @("backup","artifacts") -and !$env:BIZMATH_POSTGRES_ADMIN_DSN) {
        . (Join-Path $PSScriptRoot "db_session.ps1") -Roles admin
    }
    if ($Action -eq "update" -and !$env:BIZMATH_POSTGRES_WRITE_DSN) {
        $writer = Join-Path $env:USERPROFILE ".bizmath/cloud/bizmath-postgres-writer.clixml"
        if (Test-Path -LiteralPath $writer) { . (Join-Path $PSScriptRoot "db_session.ps1") -Roles writer }
    }
    & $pythonBin @pythonArgs -m src.platform_data.ops $Action @Options
    exit $LASTEXITCODE
} finally { Pop-Location }
