[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$DataDir,
    [Parameter(Mandatory)][string]$Python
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
