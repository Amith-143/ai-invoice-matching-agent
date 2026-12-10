# One-time / resumable local MySQL 8, migration, & least-privilege bootstrap for Deccan Retail Invoice Matching Agent.
# Run in PowerShell 5.1 from the repository root:
#   Fresh setup:   .\scripts\setup_local_mysql.ps1
#   Resume setup:  .\scripts\setup_local_mysql.ps1 -Resume
# Secrets are written directly to .env and never printed to the terminal.
# The MySQL root/admin password is kept only in memory for this run and is NEVER saved to .env.

param(
    [switch]$Resume,
    [switch]$ForceOverwriteEnv,
    [switch]$SkipMigrate
)

$ErrorActionPreference = "Stop"

function Get-SecureRandomInt {
    <#
    .SYNOPSIS
    Unbiased cryptographically secure random integer in [0, MaxExclusive) compatible with Windows PowerShell 5.1 / .NET 4.8.
    #>
    param(
        [Parameter(Mandatory = $true)]
        [System.Security.Cryptography.RandomNumberGenerator]$Rng,
        [Parameter(Mandatory = $true)]
        [int]$MaxExclusive
    )
    if ($MaxExclusive -le 0) {
        throw "MaxExclusive must be positive."
    }
    if ($MaxExclusive -eq 1) {
        return 0
    }
    [uint64]$range = [uint64]4294967296
    [uint64]$max = [uint64]$MaxExclusive
    [uint64]$limit = $range - ($range % $max)
    $buf = New-Object byte[] 4
    while ($true) {
        $Rng.GetBytes($buf)
        [uint64]$val = [uint64]([System.BitConverter]::ToUInt32($buf, 0))
        if ($val -lt $limit) {
            return [int]($val % $max)
        }
    }
}

function New-RandomHex {
    param([int]$Bytes = 32)
    if ($Bytes -le 0) {
        throw "Bytes must be positive."
    }
    $buf = New-Object byte[] $Bytes
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try {
        $rng.GetBytes($buf)
    }
    finally {
        $rng.Dispose()
    }
    return ([System.BitConverter]::ToString($buf) -replace "-", "").ToLowerInvariant()
}

function New-RandomDbPassword {
    param([int]$Length = 24)
    if ($Length -lt 12) {
        throw "Password length must be at least 12 characters."
    }
    $upper = "ABCDEFGHJKLMNPQRSTUVWXYZ"
    $lower = "abcdefghijkmnopqrstuvwxyz"
    $digits = "23456789"
    $symbols = "!#%^*_-="
    $all = $upper + $lower + $digits + $symbols

    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try {
        $chars = New-Object System.Collections.Generic.List[char]
        $chars.Add($upper[(Get-SecureRandomInt -Rng $rng -MaxExclusive $upper.Length)])
        $chars.Add($lower[(Get-SecureRandomInt -Rng $rng -MaxExclusive $lower.Length)])
        $chars.Add($digits[(Get-SecureRandomInt -Rng $rng -MaxExclusive $digits.Length)])
        $chars.Add($symbols[(Get-SecureRandomInt -Rng $rng -MaxExclusive $symbols.Length)])
        while ($chars.Count -lt $Length) {
            $chars.Add($all[(Get-SecureRandomInt -Rng $rng -MaxExclusive $all.Length)])
        }
        for ($i = $chars.Count - 1; $i -gt 0; $i--) {
            $j = Get-SecureRandomInt -Rng $rng -MaxExclusive ($i + 1)
            $tmp = $chars[$i]
            $chars[$i] = $chars[$j]
            $chars[$j] = $tmp
        }
        return -join $chars
    }
    finally {
        $rng.Dispose()
    }
}

function Read-DotEnvMap {
    param([Parameter(Mandatory = $true)][string]$Path)
    $map = @{}
    foreach ($rawLine in [System.IO.File]::ReadAllLines($Path, [System.Text.Encoding]::UTF8)) {
        $line = $rawLine.Trim()
        if (-not $line -or $line.StartsWith("#")) { continue }
        $idx = $line.IndexOf("=")
        if ($idx -lt 1) { continue }
        $key = $line.Substring(0, $idx).Trim()
        $val = $line.Substring($idx + 1).Trim()
        if ($val.Length -ge 2 -and (($val.StartsWith('"') -and $val.EndsWith('"')) -or ($val.StartsWith("'") -and $val.EndsWith("'")))) {
            $val = $val.Substring(1, $val.Length - 2)
        }
        $map[$key] = $val
    }
    return $map
}

function Assert-SafeDbIdentifier {
    param([string]$Value, [string]$Label)
    if (-not $Value -or $Value -notmatch "^[A-Za-z0-9_]+$") {
        throw "Unsafe $Label in .env: '$Value'"
    }
}

function Resolve-SetupPlan {
    param(
        [Parameter(Mandatory = $true)][string]$EnvPath,
        [switch]$Resume,
        [switch]$ForceOverwriteEnv
    )
    if ($Resume -and $ForceOverwriteEnv) {
        throw "Cannot combine -Resume and -ForceOverwriteEnv. Use -Resume to keep existing .env credentials."
    }

    $envExists = Test-Path $EnvPath
    if ($Resume) {
        if (-not $envExists) {
            throw "Cannot -Resume because .env does not exist at $EnvPath. Run without -Resume for initial setup."
        }
        $cfg = Read-DotEnvMap -Path $EnvPath
        foreach ($req in @("DB_HOST", "DB_PORT", "DB_NAME", "DB_TEST_NAME", "DB_APP_USER", "DB_APP_PASSWORD", "DB_MIGRATION_USER", "DB_MIGRATION_PASSWORD", "CSRF_SECRET")) {
            if (-not $cfg.ContainsKey($req) -or [string]::IsNullOrWhiteSpace($cfg[$req]) -or $cfg[$req].StartsWith("CHANGE_ME")) {
                throw "Existing .env is missing or has placeholder value for '$req'; cannot resume safely."
            }
        }
        Assert-SafeDbIdentifier $cfg["DB_NAME"] "DB_NAME"
        Assert-SafeDbIdentifier $cfg["DB_TEST_NAME"] "DB_TEST_NAME"
        Assert-SafeDbIdentifier $cfg["DB_APP_USER"] "DB_APP_USER"
        Assert-SafeDbIdentifier $cfg["DB_MIGRATION_USER"] "DB_MIGRATION_USER"

        return [PSCustomObject]@{
            Mode            = "Resume"
            WriteEnv        = $false
            RotatePasswords = $false
            DbHost          = $cfg["DB_HOST"]
            DbPort          = $cfg["DB_PORT"]
            DbName          = $cfg["DB_NAME"]
            DbTestName      = $cfg["DB_TEST_NAME"]
            AppUser         = $cfg["DB_APP_USER"]
            AppPass         = $cfg["DB_APP_PASSWORD"]
            MigratorUser    = $cfg["DB_MIGRATION_USER"]
            MigratorPass    = $cfg["DB_MIGRATION_PASSWORD"]
            CsrfSecret      = $cfg["CSRF_SECRET"]
        }
    }

    if ($envExists -and (-not $ForceOverwriteEnv)) {
        throw ".env already exists at $EnvPath. Pass -Resume to continue an interrupted setup using existing .env credentials (without overwriting .env), or pass -ForceOverwriteEnv only if you intentionally want to overwrite .env and rotate DB credentials."
    }

    return [PSCustomObject]@{
        Mode            = if ($ForceOverwriteEnv) { "ForceReset" } else { "Fresh" }
        WriteEnv        = $true
        RotatePasswords = $true
        DbHost          = "127.0.0.1"
        DbPort          = "3306"
        DbName          = "invoice_agent"
        DbTestName      = "invoice_agent_test"
        AppUser         = "invoice_app_user"
        AppPass         = (New-RandomDbPassword 24)
        MigratorUser    = "invoice_migrator"
        MigratorPass    = (New-RandomDbPassword 24)
        CsrfSecret      = (New-RandomHex 32)
    }
}

function Build-BootstrapSql {
    param([Parameter(Mandatory = $true)]$Plan)

    $migPassSql = $Plan.MigratorPass.Replace("\", "\\").Replace("'", "''")
    $appPassSql = $Plan.AppPass.Replace("\", "\\").Replace("'", "''")

    # Always synchronize MySQL account credentials on both 127.0.0.1 and localhost
    # with the planned/existing .env credentials so CREATE USER IF NOT EXISTS can
    # never leave an existing MySQL account holding a stale password during -Resume.
    # Note: invoice_migrator never receives WITH GRANT OPTION.
    return @"
CREATE DATABASE IF NOT EXISTS ``$($Plan.DbName)`` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE DATABASE IF NOT EXISTS ``$($Plan.DbTestName)`` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;

CREATE USER IF NOT EXISTS '$($Plan.MigratorUser)'@'127.0.0.1' IDENTIFIED BY '$migPassSql';
CREATE USER IF NOT EXISTS '$($Plan.MigratorUser)'@'localhost' IDENTIFIED BY '$migPassSql';
CREATE USER IF NOT EXISTS '$($Plan.AppUser)'@'127.0.0.1' IDENTIFIED BY '$appPassSql';
CREATE USER IF NOT EXISTS '$($Plan.AppUser)'@'localhost' IDENTIFIED BY '$appPassSql';

ALTER USER '$($Plan.MigratorUser)'@'127.0.0.1' IDENTIFIED BY '$migPassSql';
ALTER USER '$($Plan.MigratorUser)'@'localhost' IDENTIFIED BY '$migPassSql';
ALTER USER '$($Plan.AppUser)'@'127.0.0.1' IDENTIFIED BY '$appPassSql';
ALTER USER '$($Plan.AppUser)'@'localhost' IDENTIFIED BY '$appPassSql';

GRANT ALL PRIVILEGES ON ``$($Plan.DbName)``.* TO '$($Plan.MigratorUser)'@'127.0.0.1';
GRANT ALL PRIVILEGES ON ``$($Plan.DbName)``.* TO '$($Plan.MigratorUser)'@'localhost';
GRANT ALL PRIVILEGES ON ``$($Plan.DbTestName)``.* TO '$($Plan.MigratorUser)'@'127.0.0.1';
GRANT ALL PRIVILEGES ON ``$($Plan.DbTestName)``.* TO '$($Plan.MigratorUser)'@'localhost';

FLUSH PRIVILEGES;
"@
}

function Build-EnvFileContent {
    param([Parameter(Mandatory = $true)]$Plan)
    return @"
APP_NAME=Deccan Retail Invoice Matching Agent
APP_ENV=local
LOG_LEVEL=INFO

BACKEND_HOST=127.0.0.1
BACKEND_PORT=8000
FRONTEND_ORIGIN=http://localhost:5173

DB_HOST=$($Plan.DbHost)
DB_PORT=$($Plan.DbPort)
DB_NAME=$($Plan.DbName)
DB_TEST_NAME=$($Plan.DbTestName)
DB_APP_USER=$($Plan.AppUser)
DB_APP_PASSWORD=$($Plan.AppPass)
DB_MIGRATION_USER=$($Plan.MigratorUser)
DB_MIGRATION_PASSWORD=$($Plan.MigratorPass)

CSRF_SECRET=$($Plan.CsrfSecret)
SESSION_TTL_MINUTES=480
COOKIE_SAMESITE=lax
COOKIE_SECURE=false

UPLOAD_STORAGE_DIR=./data/uploads
MAX_UPLOAD_SIZE_MB=15

LLM_PROVIDER=gemini
GEMINI_API_KEY=CHANGE_ME_GEMINI_API_KEY
GEMINI_MODEL=gemini-2.5-flash
LLM_TIMEOUT_SECONDS=30
LLM_MAX_RETRIES=2
USE_MOCK_LLM=true

AUDIT_RETENTION_YEARS=7
BACKUP_STORAGE_DIR=./data/backups
"@
}

function Invoke-SetupLocalMySql {
    param(
        [switch]$Resume,
        [switch]$ForceOverwriteEnv,
        [switch]$SkipMigrate
    )

    $RepoRoot = Split-Path -Parent $PSScriptRoot
    $EnvPath = Join-Path $RepoRoot ".env"
    $BackendDir = Join-Path $RepoRoot "backend"
    $AlembicExe = Join-Path $RepoRoot ".venv\Scripts\alembic.exe"
    $PythonExe = Join-Path $RepoRoot ".venv\Scripts\python.exe"
    $GrantsScript = Join-Path $PSScriptRoot "apply_app_grants.py"
    $MysqlExe = "C:\Program Files\MySQL\MySQL Server 8.0\bin\mysql.exe"

    if (-not (Test-Path $MysqlExe)) {
        throw "MySQL 8 client not found at $MysqlExe"
    }

    $Plan = Resolve-SetupPlan -EnvPath $EnvPath -Resume:$Resume -ForceOverwriteEnv:$ForceOverwriteEnv

    $RootSec = Read-Host "Enter your local MySQL 'root' password (input hidden; never saved)" -AsSecureString
    $Bstr = [System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($RootSec)
    $RootPlain = [System.Runtime.InteropServices.Marshal]::PtrToStringAuto($Bstr)
    [System.Runtime.InteropServices.Marshal]::ZeroFreeBSTR($Bstr)

    $Sql = Build-BootstrapSql -Plan $Plan

    $env:MYSQL_PWD = $RootPlain
    $env:MYSQL_ADMIN_USER = "root"
    $env:MYSQL_ADMIN_PWD = $RootPlain
    try {
        $Sql | & $MysqlExe -h $Plan.DbHost -P $Plan.DbPort -u root
        if ($LASTEXITCODE -ne 0) {
            throw "MySQL initialization exited with code $LASTEXITCODE"
        }

        if ($Plan.WriteEnv) {
            $EnvContent = Build-EnvFileContent -Plan $Plan
            [System.IO.File]::WriteAllText($EnvPath, $EnvContent, [System.Text.UTF8Encoding]::new($false))
            Write-Host "MySQL databases/users initialized and .env written locally (secrets suppressed)."
        }
        else {
            Write-Host "Resuming interrupted setup using existing .env (file untouched, passwords not rotated)."
        }

        if (-not $SkipMigrate) {
            if ((Test-Path $AlembicExe) -and (Test-Path $PythonExe)) {
                Push-Location $BackendDir
                try {
                    $env:ALEMBIC_DATABASE_NAME = $Plan.DbName
                    & $AlembicExe upgrade head
                    if ($LASTEXITCODE -ne 0) { throw "Alembic upgrade failed on $($Plan.DbName)." }

                    $env:ALEMBIC_DATABASE_NAME = $Plan.DbTestName
                    & $AlembicExe upgrade head
                    if ($LASTEXITCODE -ne 0) { throw "Alembic upgrade failed on $($Plan.DbTestName)." }
                }
                finally {
                    Remove-Item Env:ALEMBIC_DATABASE_NAME -ErrorAction SilentlyContinue
                    Pop-Location
                }

                $env:TARGET_DB_NAME = $Plan.DbName
                & $PythonExe $GrantsScript
                if ($LASTEXITCODE -ne 0) { throw "apply_app_grants.py failed on $($Plan.DbName)." }

                $env:TARGET_DB_NAME = $Plan.DbTestName
                & $PythonExe $GrantsScript
                if ($LASTEXITCODE -ne 0) { throw "apply_app_grants.py failed on $($Plan.DbTestName)." }

                Remove-Item Env:TARGET_DB_NAME -ErrorAction SilentlyContinue

                foreach ($envKey in @("DB_HOST", "DB_PORT", "DB_NAME", "DB_TEST_NAME", "DB_APP_USER", "DB_APP_PASSWORD", "DB_MIGRATION_USER", "DB_MIGRATION_PASSWORD")) {
                    if (Test-Path "Env:$envKey") {
                        Write-Warning "Shell environment variable '$envKey' is set and overrides .env in Pydantic Settings."
                    }
                }

                # Verify app user authentication & SELECT 1 connectivity on both databases (no secrets printed).
                Push-Location $BackendDir
                try {
                    & $PythonExe -c "import sys; sys.path.insert(0, '.'); from sqlalchemy import create_engine, text; from app.core.config import get_settings; s = get_settings(); engs = [create_engine(s.build_mysql_url(use_migrator=False, database_name=db)) for db in (s.DB_NAME, s.DB_TEST_NAME)]; [(e.connect().close(), e.dispose()) for e in engs]"
                    if ($LASTEXITCODE -ne 0) { throw "App-user connectivity verification failed after grants." }
                }
                finally {
                    Pop-Location
                }
                Write-Host "Alembic migrations, least-privilege app grants, and app-user connectivity verified."
            }
            else {
                Write-Warning "Python .venv not found; create .venv and re-run .\scripts\setup_local_mysql.ps1 -Resume."
            }
        }
    }
    finally {
        Remove-Item Env:MYSQL_PWD -ErrorAction SilentlyContinue
        Remove-Item Env:MYSQL_ADMIN_USER -ErrorAction SilentlyContinue
        Remove-Item Env:MYSQL_ADMIN_PWD -ErrorAction SilentlyContinue
        Remove-Item Env:TARGET_DB_NAME -ErrorAction SilentlyContinue
        $RootPlain = $null
    }
}

if ($MyInvocation.InvocationName -ne '.') {
    Invoke-SetupLocalMySql -Resume:$Resume -ForceOverwriteEnv:$ForceOverwriteEnv -SkipMigrate:$SkipMigrate
}
