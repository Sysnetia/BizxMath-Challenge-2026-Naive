[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$DataDir,
    [Parameter(Mandatory)][string]$Python,
    [string]$CredentialDirectory = (Join-Path $env:USERPROFILE '.bizmath/cloud')
)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$store = (Resolve-Path -LiteralPath $DataDir).Path
$logs = Join-Path $store 'raw/pipeline/scheduler'
[IO.Directory]::CreateDirectory($logs) | Out-Null
$id = [DateTime]::UtcNow.ToString('yyyyMMddTHHmmssfffZ')
$log = Join-Path $logs ($id + '.log')
$env:PYTHONUTF8 = '1'
$env:BIZMATH_SCHEDULER_INVOCATION = $id
$env:BIZMATH_DATABASE_PATH = Join-Path $store 'raw/platform/bizmath-v7.sqlite3'
# A missing cloud login leaves the local branches available.
$writerFile = Join-Path $CredentialDirectory 'bizmath-postgres-writer.clixml'
$writerStatus='MISSING_PROFILE_FILE'
if (Test-Path -LiteralPath $writerFile) {
    try { . (Join-Path $PSScriptRoot 'db_session.ps1') -Roles writer -PythonBin $Python -CredentialDirectory $CredentialDirectory; $writerStatus='CONFIGURED' }
    catch { $writerStatus=$_.Exception.GetType().Name+' at '+[IO.Path]::GetFileName($_.InvocationInfo.ScriptName)+' line '+$_.InvocationInfo.ScriptLineNumber }
}
@{writer=$writerStatus; configured=[bool]$env:BIZMATH_POSTGRES_WRITE_DSN; invocation=$id} |
    ConvertTo-Json | Set-Content -Encoding UTF8 -LiteralPath (Join-Path $logs 'last-writer-check.json')
Set-Location -LiteralPath $root
try {
    $process = Start-Process -FilePath $Python -WindowStyle Hidden -Wait -PassThru `
        -ArgumentList ('-B -m src.pipeline daily --data-dir "' + $store + '"') `
        -WorkingDirectory $root -RedirectStandardOutput $log `
        -RedirectStandardError (Join-Path $logs ($id + '.stderr'))
    exit $process.ExitCode
}
catch {
    [IO.File]::AppendAllText($log, $_.Exception.Message)
    exit 1
}
