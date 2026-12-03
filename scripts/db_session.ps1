# Dot-source to configure named logins for this Windows user's process.
[CmdletBinding()]
param(
    [ValidateSet('admin','reader','writer')][string[]]$Roles = @('reader'),
    [switch]$InitializeLogins,
    [string]$PythonBin = 'python',
    [string]$CredentialDirectory = (Join-Path $env:USERPROFILE '.bizmath/cloud')
)
$ErrorActionPreference = 'Stop'
$directory = $CredentialDirectory
$server = 'bizmath-postgres.postgres.database.azure.com'
$ca = (& $PythonBin -c "import certifi; print(certifi.where())").Trim()
if ($LASTEXITCODE -ne 0 -or !(Test-Path -LiteralPath $ca)) { throw 'Install certifi for verified TLS.' }
if ($InitializeLogins) { $Roles = @('admin','reader','writer') }
foreach ($role in $Roles) {
    $file = Join-Path $directory "bizmath-postgres-$role.clixml"
    if ($InitializeLogins -and $role -ne 'admin' -and !(Test-Path -LiteralPath $file)) {
        $bytes = [byte[]]::new(48)
        $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
        try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
        $secure = ConvertTo-SecureString ([Convert]::ToBase64String($bytes)) -AsPlainText -Force
        $user = if ($role -eq 'reader') { 'bizmath_web' } else { 'bizmath_etl' }
        [Management.Automation.PSCredential]::new($user,$secure) | Export-Clixml -LiteralPath $file -NoClobber
    }
    $cred = Import-Clixml -LiteralPath $file
    $user = [Uri]::EscapeDataString($cred.UserName)
    $escaped = [Uri]::EscapeDataString($cred.GetNetworkCredential().Password)
    $tls = [Uri]::EscapeDataString($ca)
    $key = @{admin='ADMIN'; reader='READ'; writer='WRITE'}[$role]
    $dsn = "postgresql://${user}:${escaped}@${server}:5432/bizmath?sslmode=verify-full&sslrootcert=$tls&connect_timeout=10"
    [Environment]::SetEnvironmentVariable("BIZMATH_POSTGRES_${key}_DSN",$dsn,'Process')
}
if ($InitializeLogins) {
    & $PythonBin -m src.platform_data.postgres_logins
    if ($LASTEXITCODE -ne 0) { throw 'Database login configuration failed.' }
}
Remove-Variable cred,escaped,dsn -ErrorAction SilentlyContinue
