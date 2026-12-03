# Dot-source to configure named logins for this Windows user's process.
[CmdletBinding()]
param(
    [ValidateSet('admin','reader','writer','teammetadata')][string[]]$Roles = @('reader'),
    [switch]$InitializeLogins,
    [switch]$InitializeTeamMetadata,
    [string]$PythonBin = 'python',
    [string]$CredentialDirectory = (Join-Path $env:USERPROFILE '.bizmath/cloud')
)
$ErrorActionPreference = 'Stop'
$server = 'bizmath-postgres.postgres.database.azure.com'
$preflightScript = Join-Path $PSScriptRoot 'operator_ip.py'
if ($env:BIZMATH_SCHEDULER_INVOCATION) {
    # The scheduled process has no interactive console. Bound the whole preflight,
    # including DNS resolution and Azure CLI startup, before loading any login.
    $info = New-Object System.Diagnostics.ProcessStartInfo
    $info.FileName = $PythonBin
    $info.Arguments = '"{0}" session' -f $preflightScript
    $info.UseShellExecute = $false
    $info.CreateNoWindow = $true
    $info.RedirectStandardInput = $true
    $info.RedirectStandardOutput = $true
    $info.RedirectStandardError = $true
    $preflight = [Diagnostics.Process]::Start($info)
    try {
        $preflight.StandardInput.Close()
        $stdout = $preflight.StandardOutput.ReadToEndAsync()
        $stderr = $preflight.StandardError.ReadToEndAsync()
        if ($preflight.WaitForExit(55000)) {
            if ($preflight.ExitCode -ne 0) { throw 'PostgreSQL IP preflight failed.' }
            if ($stdout.Wait(1000)) { $stdout.Result.Trim() }
        } else {
            $preflight.Kill()
            $tcp = New-Object Net.Sockets.TcpClient
            try {
                $probe = $tcp.ConnectAsync($server, 5432)
                if (!$probe.Wait(5000) -or !$tcp.Connected) { throw 'PostgreSQL route check timed out.' }
                'TCP_REACHABLE_PREFLIGHT_TIMEOUT'
            } finally { $tcp.Dispose() }
        }
    } finally { $preflight.Dispose() }
} else {
    & $PythonBin $preflightScript session
    if ($LASTEXITCODE -ne 0) { throw 'PostgreSQL preflight failed. See docs/DATABASE_HANDOVER.md.' }
}
$directory = $CredentialDirectory
$ca = (& $PythonBin -c "import certifi; print(certifi.where())").Trim()
if ($LASTEXITCODE -ne 0 -or !(Test-Path -LiteralPath $ca)) { throw 'Install certifi for verified TLS.' }
if ($InitializeLogins) { $Roles = @('admin','reader','writer') }
if ($InitializeTeamMetadata) { $Roles = @('admin','teammetadata') }
foreach ($role in $Roles) {
    $file = Join-Path $directory "bizmath-postgres-$role.clixml"
    if (($InitializeLogins -or $InitializeTeamMetadata) -and $role -ne 'admin' -and !(Test-Path -LiteralPath $file)) {
        $bytes = [byte[]]::new(48)
        $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
        try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
        $secure = ConvertTo-SecureString ([Convert]::ToBase64String($bytes)) -AsPlainText -Force
        $user = if ($role -eq 'teammetadata') { 'bizmath_team_catalog_web' } elseif ($role -eq 'reader') { 'bizmath_web' } else { 'bizmath_etl' }
        [Management.Automation.PSCredential]::new($user,$secure) | Export-Clixml -LiteralPath $file -NoClobber
    }
    $cred = Import-Clixml -LiteralPath $file
    $user = [Uri]::EscapeDataString($cred.UserName)
    $escaped = [Uri]::EscapeDataString($cred.GetNetworkCredential().Password)
    $tls = [Uri]::EscapeDataString($ca)
    $key = @{admin='ADMIN'; reader='READ'; writer='WRITE';teammetadata='TEAM_METADATA'}[$role]
    $dsn = "postgresql://${user}:${escaped}@${server}:5432/bizmath?sslmode=verify-full&sslrootcert=$tls&connect_timeout=10"
    [Environment]::SetEnvironmentVariable("BIZMATH_POSTGRES_${key}_DSN",$dsn,'Process')
}
if ($InitializeLogins) {
    & $PythonBin -m src.platform_data.postgres_logins
    if ($LASTEXITCODE -ne 0) { throw 'Database login configuration failed.' }
}
if ($InitializeTeamMetadata) {
    & $PythonBin -m src.platform_data.team_cloud_metadata
    if ($LASTEXITCODE -ne 0) { throw 'Private metadata reader configuration failed.' }
}
Remove-Variable cred,escaped,dsn -ErrorAction SilentlyContinue
