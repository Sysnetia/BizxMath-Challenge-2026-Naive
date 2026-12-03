param(
    [Parameter(Position=0)] [string]$Action = "start",
    [Parameter(ValueFromRemainingArguments=$true)] [string[]]$Options
)
$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
$pythonBin = $env:BIZMATH_PYTHON
if (-not $pythonBin) {
    $localPython = Join-Path $projectRoot ".venv/Scripts/python.exe"
    $pythonBin = if (Test-Path -LiteralPath $localPython) { $localPython } else { "python" }
}
Push-Location -LiteralPath $projectRoot
try {
    if ($Action -eq "start" -and $Options -notcontains "research" -and $Options -notcontains "offline" -and !$env:BIZMATH_POSTGRES_READ_DSN) {
        $localReader = Join-Path $env:USERPROFILE ".bizmath/cloud/bizmath-postgres-reader.clixml"
        if (Test-Path -LiteralPath $localReader) {
            . (Join-Path $PSScriptRoot "db_session.ps1") -Roles reader
        }
    }
    if ($Action -in @("backup","artifacts") -and !$env:BIZMATH_POSTGRES_ADMIN_DSN) {
        . (Join-Path $PSScriptRoot "db_session.ps1") -Roles admin
    }
    if ($Action -eq "update" -and !$env:BIZMATH_POSTGRES_WRITE_DSN) {
        $writer = Join-Path $env:USERPROFILE ".bizmath/cloud/bizmath-postgres-writer.clixml"
        if (Test-Path -LiteralPath $writer) { . (Join-Path $PSScriptRoot "db_session.ps1") -Roles writer }
    }
    & $pythonBin -m src.platform_data.ops $Action @Options
    exit $LASTEXITCODE
} finally { Pop-Location }
