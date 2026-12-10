# Automated Windows PowerShell 5.1 tests for scripts/setup_local_mysql.ps1
# Does NOT connect to MySQL or modify workspace files.

$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$TargetScript = Join-Path $RepoRoot "scripts\setup_local_mysql.ps1"

# Dot-source setup script to load functions without executing Invoke-SetupLocalMySql
. $TargetScript

function Assert-True([bool]$Cond, [string]$Msg) {
    if (-not $Cond) { throw "ASSERTION FAILED: $Msg" }
}

Write-Host "PowerShell version: $($PSVersionTable.PSVersion)"
Assert-True ($PSVersionTable.PSVersion.Major -eq 5 -and $PSVersionTable.PSVersion.Minor -eq 1) "Expected Windows PowerShell 5.1"

# 1. Test Get-SecureRandomInt bounds and rejection-sampled CSPRNG
$rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
try {
    Assert-True ((Get-SecureRandomInt -Rng $rng -MaxExclusive 1) -eq 0) "MaxExclusive=1 must return 0"
    $seen = @{}
    for ($i = 0; $i -lt 500; $i++) {
        $v = Get-SecureRandomInt -Rng $rng -MaxExclusive 7
        Assert-True ($v -ge 0 -and $v -lt 7) "Value $v out of bounds [0, 7)"
        $seen[$v] = $true
    }
    Assert-True ($seen.Count -eq 7) "Expected all 7 buckets covered across 500 draws"
}
finally {
    $rng.Dispose()
}

# 2. Password length, character-set validation, and uniqueness
$pwSet = New-Object 'System.Collections.Generic.HashSet[string]'
for ($i = 0; $i -lt 50; $i++) {
    $pw = New-RandomDbPassword 24
    Assert-True ($pw.Length -eq 24) "Password length must be 24"
    Assert-True ($pw -cmatch "[A-Z]") "Missing uppercase in password"
    Assert-True ($pw -cmatch "[a-z]") "Missing lowercase in password"
    Assert-True ($pw -match "[0-9]") "Missing digit in password"
    Assert-True ($pw -match "[!#%^*_\-=]") "Missing symbol in password"
    Assert-True ($pw -notmatch "['""\\$@/:]") "Disallowed character found in password"
    Assert-True ($pwSet.Add($pw)) "Duplicate password generated!"
}

$hexSet = New-Object 'System.Collections.Generic.HashSet[string]'
for ($i = 0; $i -lt 25; $i++) {
    $h = New-RandomHex 32
    Assert-True ($h -match "^[0-9a-f]{64}$") "Expected 64-char lowercase hex"
    Assert-True ($hexSet.Add($h)) "Duplicate hex secret generated!"
}

# 3. Interrupted setup recovery & .env non-overwrite tests in temp directory
$tempDir = Join-Path ([System.IO.Path]::GetTempPath()) ("inv_agent_ps_test_" + [Guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $tempDir | Out-Null
try {
    $tempEnv = Join-Path $tempDir ".env"

    # Fresh plan without .env
    $freshPlan = Resolve-SetupPlan -EnvPath $tempEnv
    Assert-True ($freshPlan.Mode -eq "Fresh") "Expected Fresh mode"
    Assert-True ($freshPlan.WriteEnv -eq $true) "Expected WriteEnv=true"
    Assert-True ($freshPlan.RotatePasswords -eq $true) "Expected RotatePasswords=true"

    $freshEnvContent = Build-EnvFileContent -Plan $freshPlan
    Assert-True ($freshEnvContent -notmatch "SESSION_SIGNING_SECRET") "SESSION_SIGNING_SECRET must not be emitted"
    Assert-True ($freshEnvContent -notmatch "MYSQL_PWD|MYSQL_ADMIN_PWD|root") "Root credentials must not appear in .env"
    [System.IO.File]::WriteAllText($tempEnv, $freshEnvContent, [System.Text.UTF8Encoding]::new($false))
    $originalBytes = [System.IO.File]::ReadAllBytes($tempEnv)

    # Normal run with existing .env must fail without modifying .env
    $threwNoResume = $false
    try {
        Resolve-SetupPlan -EnvPath $tempEnv | Out-Null
    }
    catch {
        $threwNoResume = $_.Exception.Message -like "*-Resume*"
    }
    Assert-True $threwNoResume "Existing .env without -Resume must abort with -Resume hint"

    # Mutually exclusive flags rejected
    $threwCombo = $false
    try {
        Resolve-SetupPlan -EnvPath $tempEnv -Resume -ForceOverwriteEnv | Out-Null
    }
    catch {
        $threwCombo = $true
    }
    Assert-True $threwCombo "Combining -Resume and -ForceOverwriteEnv must fail"

    # -Resume preserves credentials, does not rotate passwords, and leaves .env untouched
    $resumePlan = Resolve-SetupPlan -EnvPath $tempEnv -Resume
    Assert-True ($resumePlan.Mode -eq "Resume") "Expected Resume mode"
    Assert-True ($resumePlan.WriteEnv -eq $false) "Resume must not overwrite .env"
    Assert-True ($resumePlan.RotatePasswords -eq $false) "Resume must not rotate existing DB passwords"
    Assert-True ($resumePlan.AppPass -eq $freshPlan.AppPass) "Resume must reuse existing AppPass"
    Assert-True ($resumePlan.MigratorPass -eq $freshPlan.MigratorPass) "Resume must reuse existing MigratorPass"
    Assert-True ($resumePlan.CsrfSecret -eq $freshPlan.CsrfSecret) "Resume must reuse existing CsrfSecret"

    $resumeSql = Build-BootstrapSql -Plan $resumePlan
    Assert-True ($resumeSql -match "CREATE DATABASE IF NOT EXISTS") "Resume SQL must be idempotent"
    Assert-True ($resumeSql -match "CREATE USER IF NOT EXISTS") "Resume SQL must use CREATE USER IF NOT EXISTS"
    Assert-True ($resumeSql -match "ALTER USER 'invoice_app_user'@'127\.0\.0\.1' IDENTIFIED BY") "Resume SQL must synchronize app_user@127.0.0.1 with existing .env"
    Assert-True ($resumeSql -match "ALTER USER 'invoice_app_user'@'localhost' IDENTIFIED BY") "Resume SQL must synchronize app_user@localhost with existing .env"
    Assert-True ($resumeSql -match "ALTER USER 'invoice_migrator'@'127\.0\.0\.1' IDENTIFIED BY") "Resume SQL must synchronize migrator@127.0.0.1 with existing .env"
    Assert-True ($resumeSql -match "ALTER USER 'invoice_migrator'@'localhost' IDENTIFIED BY") "Resume SQL must synchronize migrator@localhost with existing .env"
    Assert-True ($resumeSql -notmatch "WITH GRANT OPTION") "SQL must NOT include WITH GRANT OPTION"

    $afterBytes = [System.IO.File]::ReadAllBytes($tempEnv)
    Assert-True ([System.Linq.Enumerable]::SequenceEqual($originalBytes, $afterBytes)) ".env bytes changed during Resume check"

    # Quoted .env values must strip matching outer quotes identically to Pydantic Settings
    $quotedEnv = Join-Path $tempDir ".env.quoted"
    [System.IO.File]::WriteAllText($quotedEnv, "DB_APP_PASSWORD=""Abc!#1234567""`nDB_HOST='127.0.0.1'`n", [System.Text.UTF8Encoding]::new($false))
    $parsedQuoted = Read-DotEnvMap -Path $quotedEnv
    Assert-True ($parsedQuoted["DB_APP_PASSWORD"] -eq "Abc!#1234567") "Quoted DB_APP_PASSWORD should unquote cleanly"
    Assert-True ($parsedQuoted["DB_HOST"] -eq "127.0.0.1") "Single-quoted DB_HOST should unquote cleanly"
}
finally {
    Remove-Item -Recurse -Force $tempDir -ErrorAction SilentlyContinue
}

Write-Host "ALL POWERSHELL 5.1 SETUP TESTS PASSED."
