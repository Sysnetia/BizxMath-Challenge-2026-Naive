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
& $PythonBin (Join-Path $PSScriptRoot 'operator_ip.py') session
if ($LASTEXITCODE -ne 0) { throw 'PostgreSQL preflight failed. See docs/DATABASE_HANDOVER.md.' }
$directory = $CredentialDirectory
$server = 'bizmath-postgres.postgres.database.azure.com'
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
