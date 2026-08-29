param(
    [Parameter(Mandatory = $true)] [string]$PostgreSQLArchive,
    [Parameter(Mandatory = $true)] [string]$PgvectorArchive
)

$ErrorActionPreference = "Stop"
$Root = "F:\Framewise"
$Server = Join-Path $Root "postgres\17"
$Data = Join-Path $Root "postgres\data"
$Temp = Join-Path $Root "tmp\postgres-install"
$Backend = Join-Path $Root "app\backend"

function Read-PlainSecret([string]$Prompt) {
    $secure = Read-Host $Prompt -AsSecureString
    $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    try { return [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr) }
    finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }
}

function Assert-UrlSafeSecret([string]$Value, [string]$Name) {
    if ($Value -notmatch '^[A-Za-z0-9._~-]{16,}$') {
        throw "$Name must be at least 16 URL-safe characters: letters, digits, dot, underscore, tilde, or hyphen."
    }
}

$SuperPassword = Read-PlainSecret "PostgreSQL administrator password"
$AppPassword = Read-PlainSecret "Framewise database password"
$TestPassword = Read-PlainSecret "Framewise test database password"
Assert-UrlSafeSecret $SuperPassword "Administrator password"
Assert-UrlSafeSecret $AppPassword "Application password"
Assert-UrlSafeSecret $TestPassword "Test password"

New-Item -ItemType Directory -Force -Path $Root, $Temp, (Join-Path $Root "logs") | Out-Null

if (-not (Test-Path (Join-Path $Server "bin\postgres.exe"))) {
    $PgExtract = Join-Path $Temp "postgresql"
    Remove-Item $PgExtract -Recurse -Force -ErrorAction SilentlyContinue
    Expand-Archive -Path $PostgreSQLArchive -DestinationPath $PgExtract -Force
    $PostgresExe = Get-ChildItem $PgExtract -Recurse -Filter postgres.exe | Select-Object -First 1
    if (-not $PostgresExe) { throw "postgres.exe was not found in $PostgreSQLArchive" }
    $DistributionRoot = Split-Path (Split-Path $PostgresExe.FullName -Parent) -Parent
    New-Item -ItemType Directory -Force -Path $Server | Out-Null
    Copy-Item (Join-Path $DistributionRoot "*") $Server -Recurse -Force
}

if (-not (Test-Path (Join-Path $Server "share\extension\vector.control"))) {
    $VectorExtract = Join-Path $Temp "pgvector"
    Remove-Item $VectorExtract -Recurse -Force -ErrorAction SilentlyContinue
    Expand-Archive -Path $PgvectorArchive -DestinationPath $VectorExtract -Force
    $Control = Get-ChildItem $VectorExtract -Recurse -Filter vector.control | Select-Object -First 1
    $Dll = Get-ChildItem $VectorExtract -Recurse -Filter vector.dll | Select-Object -First 1
    if (-not $Control -or -not $Dll) {
        throw "The pgvector archive must contain vector.control and vector.dll built for PostgreSQL 17 x64."
    }
    Copy-Item $Control.FullName (Join-Path $Server "share\extension\vector.control") -Force
    Get-ChildItem $Control.Directory -Filter "vector--*.sql" | ForEach-Object {
        Copy-Item $_.FullName (Join-Path $Server "share\extension\$($_.Name)") -Force
    }
    Copy-Item $Dll.FullName (Join-Path $Server "lib\vector.dll") -Force
}

$Bin = Join-Path $Server "bin"
$PasswordFile = Join-Path $Temp "postgres-password.txt"
if (-not (Test-Path (Join-Path $Data "PG_VERSION"))) {
    New-Item -ItemType Directory -Force -Path $Data | Out-Null
    Set-Content -Path $PasswordFile -Value $SuperPassword -NoNewline
    try {
        & (Join-Path $Bin "initdb.exe") -D $Data -U postgres -A scram-sha-256 --pwfile=$PasswordFile --encoding=UTF8
        if ($LASTEXITCODE -ne 0) { throw "initdb failed" }
    } finally {
        Remove-Item $PasswordFile -Force -ErrorAction SilentlyContinue
    }
    Add-Content (Join-Path $Data "postgresql.conf") "`nlisten_addresses = '127.0.0.1'`nport = 5432`npassword_encryption = 'scram-sha-256'"
    Add-Content (Join-Path $Data "pg_hba.conf") "`nhost all all 127.0.0.1/32 scram-sha-256`nhost all all ::1/128 scram-sha-256"
}

& (Join-Path $Bin "pg_ctl.exe") -D $Data -l (Join-Path $Root "logs\postgres.log") start
for ($attempt = 0; $attempt -lt 60; $attempt++) {
    & (Join-Path $Bin "pg_isready.exe") -h 127.0.0.1 -p 5432 -U postgres | Out-Null
    if ($LASTEXITCODE -eq 0) { break }
    Start-Sleep -Seconds 1
}
if ($LASTEXITCODE -ne 0) { throw "PostgreSQL did not become ready" }

$env:PGPASSWORD = $SuperPassword
$Psql = Join-Path $Bin "psql.exe"
$Createdb = Join-Path $Bin "createdb.exe"
$RoleSql = "DO `$body`$ BEGIN IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='framewise') THEN CREATE ROLE framewise LOGIN; END IF; IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='framewise_test') THEN CREATE ROLE framewise_test LOGIN; END IF; END `$body`$; ALTER ROLE framewise PASSWORD '$AppPassword'; ALTER ROLE framewise_test PASSWORD '$TestPassword';"
& $Psql -h 127.0.0.1 -U postgres -d postgres -v ON_ERROR_STOP=1 -c $RoleSql
if ($LASTEXITCODE -ne 0) { throw "Role creation failed" }

$Databases = & $Psql -h 127.0.0.1 -U postgres -d postgres -Atc "SELECT datname FROM pg_database WHERE datname IN ('framewise','framewise_test')"
if ($Databases -notcontains "framewise") { & $Createdb -h 127.0.0.1 -U postgres -O framewise framewise }
if ($Databases -notcontains "framewise_test") { & $Createdb -h 127.0.0.1 -U postgres -O framewise_test framewise_test }
& $Psql -h 127.0.0.1 -U postgres -d framewise -v ON_ERROR_STOP=1 -c "CREATE EXTENSION IF NOT EXISTS vector; CREATE EXTENSION IF NOT EXISTS pg_trgm;"
& $Psql -h 127.0.0.1 -U postgres -d framewise_test -v ON_ERROR_STOP=1 -c "CREATE EXTENSION IF NOT EXISTS vector; CREATE EXTENSION IF NOT EXISTS pg_trgm;"
Remove-Item Env:PGPASSWORD

$EnvFile = Join-Path $Backend ".env"
if (-not (Test-Path $EnvFile)) {
    @(
        "FRAMEWISE_SOURCE_ROOTS=E:\;Z:\"
        "FRAMEWISE_DATA_DIR=F:\Framewise\data"
        "FRAMEWISE_MODEL_ROOT=F:\Framewise\data\models"
        "FRAMEWISE_DATABASE_URL=postgresql+psycopg://framewise:$AppPassword@127.0.0.1:5432/framewise"
        "FRAMEWISE_TEST_DATABASE_URL=postgresql+psycopg://framewise_test:$TestPassword@127.0.0.1:5432/framewise_test"
        "FRAMEWISE_ALLOWED_ORIGINS=https://192.168.100.130"
        "FRAMEWISE_BIND_HOST=127.0.0.1"
        "FRAMEWISE_BIND_PORT=8000"
    ) | Set-Content -Path $EnvFile -Encoding UTF8
} else {
    Write-Warning "$EnvFile already exists; database settings were not overwritten."
}

$FirewallName = "Framewise HTTPS (trusted LAN)"
if (-not (Get-NetFirewallRule -DisplayName $FirewallName -ErrorAction SilentlyContinue)) {
    New-NetFirewallRule -DisplayName $FirewallName -Direction Inbound -Action Allow `
        -Protocol TCP -LocalPort 443 -LocalAddress 192.168.100.130 `
        -Profile Domain,Private | Out-Null
}

Write-Host "PostgreSQL 17, pgvector, pg_trgm, production DB, and test DB are ready on F:."
