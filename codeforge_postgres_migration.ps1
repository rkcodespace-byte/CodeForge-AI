
$ErrorActionPreference = "Stop"

$ProjectRoot = "C:\Users\HP\Documents\Projects\CODEFORGE-AI"
Set-Location $ProjectRoot

Write-Host "`n====================================================" -ForegroundColor Cyan
Write-Host " CODEFORGE AI - SQLITE TO NEON MIGRATION" -ForegroundColor Cyan
Write-Host "====================================================" -ForegroundColor Cyan

# ----------------------------------------------------
# 1. Validate required files
# ----------------------------------------------------

$RequiredFiles = @(
    "main.py",
    "requirements.txt",
    "codeforge.db",
    ".env"
)

foreach ($File in $RequiredFiles) {
    if (-not (Test-Path ".\$File")) {
        throw "Required file missing: $File"
    }
}

Write-Host "[PASS] Required project files found" -ForegroundColor Green

# ----------------------------------------------------
# 2. Validate DATABASE_URL without displaying it
# ----------------------------------------------------

$DatabaseLine = Get-Content ".\.env" |
    Where-Object { $_ -match '^\s*DATABASE_URL\s*=' } |
    Select-Object -First 1

if (-not $DatabaseLine) {
    throw "DATABASE_URL is missing from .env"
}

$DatabaseUrl = ($DatabaseLine -replace '^\s*DATABASE_URL\s*=\s*', '').Trim().Trim('"').Trim("'")

if ($DatabaseUrl -notmatch '^postgres(ql)?://[^:]+:.+@.+') {
    throw "DATABASE_URL does not appear to be a valid PostgreSQL connection URL"
}

if ($DatabaseUrl -match 'YOUR_|REPLACE_ME|CHANGE_ME|PLACEHOLDER') {
    throw "DATABASE_URL contains a placeholder"
}

Remove-Variable DatabaseUrl

Write-Host "[PASS] PostgreSQL connection string format validated" -ForegroundColor Green

# ----------------------------------------------------
# 3. Validate Docker
# ----------------------------------------------------

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    throw "Docker is not installed or not available in PATH"
}

docker info *> $null

if ($LASTEXITCODE -ne 0) {
    throw "Docker Desktop is not running. Start Docker Desktop and retry."
}

Write-Host "[PASS] Docker engine available" -ForegroundColor Green

# ----------------------------------------------------
# 4. Create timestamped backup
# ----------------------------------------------------

$Timestamp = Get-Date -Format "yyyyMMdd-HHmmss"

$BackupDirectory = Join-Path `
    $ProjectRoot `
    "backup-postgres-migration-$Timestamp"

New-Item -ItemType Directory -Path $BackupDirectory | Out-Null

foreach ($File in $RequiredFiles) {
    Copy-Item `
        -LiteralPath (Join-Path $ProjectRoot $File) `
        -Destination $BackupDirectory
}

Write-Host "[PASS] Backup created: $BackupDirectory" -ForegroundColor Green

# ----------------------------------------------------
# 5. Generate separate Python migration utility
# ----------------------------------------------------

$PythonCode = @'
import os
import sys
import sqlite3
from pathlib import Path

import psycopg


DB_PATH = Path("/workspace/codeforge.db")

TABLES = ("users", "analysis_history", "revoked_tokens")

COLUMNS = {
    "users": (
        "id",
        "email",
        "password_hash",
        "password_salt",
        "created_at",
    ),
    "analysis_history": (
        "id",
        "user_id",
        "feature",
        "summary",
        "created_at",
    ),
    "revoked_tokens": (
        "jti",
        "expires_at",
        "revoked_at",
    ),
}


def log(message):
    print(message, flush=True)


def validate_source():
    if not DB_PATH.is_file():
        raise RuntimeError("SQLite database does not exist.")

    connection = sqlite3.connect(
        f"file:{DB_PATH.as_posix()}?mode=ro",
        uri=True,
    )

    try:
        integrity = connection.execute(
            "PRAGMA integrity_check"
        ).fetchone()[0]

        if integrity != "ok":
            raise RuntimeError(
                f"SQLite integrity check failed: {integrity}"
            )

        foreign_errors = connection.execute(
            "PRAGMA foreign_key_check"
        ).fetchall()

        if foreign_errors:
            raise RuntimeError(
                f"SQLite foreign key violations: {foreign_errors}"
            )

        existing_tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type = 'table'"
            )
        }

        missing = set(TABLES) - existing_tables

        if missing:
            raise RuntimeError(
                f"Missing SQLite tables: {sorted(missing)}"
            )

        records = {}

        for table in TABLES:
            columns = ", ".join(COLUMNS[table])

            records[table] = connection.execute(
                f"SELECT {columns} FROM {table} "
                f"ORDER BY {COLUMNS[table][0]}"
            ).fetchall()

        return records

    finally:
        connection.close()


def migrate():
    dsn = os.environ.get("DATABASE_URL")

    if not dsn:
        raise RuntimeError("DATABASE_URL is unavailable.")

    if not dsn.startswith(("postgres://", "postgresql://")):
        raise RuntimeError("Invalid PostgreSQL URL scheme.")

    log("\nSTEP 1: Validating SQLite source")

    source = validate_source()

    for table in TABLES:
        log(
            f"[PASS] SQLite {table}: "
            f"{len(source[table])} records"
        )

    log("\nSTEP 2: Connecting to Neon PostgreSQL")

    with psycopg.connect(
        dsn,
        connect_timeout=30,
    ) as pg:

        log("[PASS] PostgreSQL connection established")

        with pg.cursor() as cursor:

            # Create compatible tables if they do not exist.
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    id BIGINT GENERATED BY DEFAULT AS IDENTITY
                        PRIMARY KEY,
                    email TEXT UNIQUE NOT NULL,
                    password_hash TEXT NOT NULL,
                    password_salt TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
            """)

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS analysis_history (
                    id BIGINT GENERATED BY DEFAULT AS IDENTITY
                        PRIMARY KEY,
                    user_id BIGINT NOT NULL
                        REFERENCES users(id),
                    feature TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
            """)

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS revoked_tokens (
                    jti TEXT PRIMARY KEY,
                    expires_at BIGINT NOT NULL,
                    revoked_at TEXT NOT NULL
                )
            """)

            log("[PASS] PostgreSQL table definitions checked")

            # Refuse to merge with existing records.
            for table in TABLES:
                cursor.execute(
                    f"SELECT COUNT(*) FROM {table}"
                )

                count = cursor.fetchone()[0]

                if count != 0:
                    raise RuntimeError(
                        f"Migration refused: PostgreSQL table "
                        f"{table} already contains {count} records. "
                        "No existing records will be overwritten."
                    )

            log("[PASS] All destination tables are empty")

            # Insert in foreign-key dependency order.
            for table in TABLES:
                columns = COLUMNS[table]

                if not source[table]:
                    log(
                        f"[INFO] {table}: no source records"
                    )
                    continue

                column_sql = ", ".join(columns)
                placeholders = ", ".join(
                    ["%s"] * len(columns)
                )

                query = (
                    f"INSERT INTO {table} "
                    f"({column_sql}) "
                    f"VALUES ({placeholders})"
                )

                cursor.executemany(
                    query,
                    source[table],
                )

                log(
                    f"[PASS] Inserted {len(source[table])} "
                    f"records into {table}"
                )

            # Reset identity sequences to the migrated IDs.
            for table in ("users", "analysis_history"):
                cursor.execute(
                    f"""
                    SELECT setval(
                        pg_get_serial_sequence(%s, 'id'),
                        COALESCE(MAX(id), 1),
                        COUNT(*) > 0
                    )
                    FROM {table}
                    """,
                    (table,),
                )

            log("[PASS] PostgreSQL identity sequences synchronized")

            # Verify counts and exact record contents.
            log("\nSTEP 3: Verifying migrated records")

            for table in TABLES:
                columns = COLUMNS[table]
                column_sql = ", ".join(columns)

                cursor.execute(
                    f"SELECT COUNT(*) FROM {table}"
                )

                destination_count = cursor.fetchone()[0]

                if destination_count != len(source[table]):
                    raise RuntimeError(
                        f"Record count mismatch in {table}"
                    )

                cursor.execute(
                    f"SELECT {column_sql} FROM {table} "
                    f"ORDER BY {columns[0]}"
                )

                destination_rows = cursor.fetchall()

                if destination_rows != source[table]:
                    raise RuntimeError(
                        f"Exact record verification failed for {table}"
                    )

                log(
                    f"[PASS] {table}: "
                    f"{destination_count} records verified"
                )

            # Final foreign-key verification.
            cursor.execute("""
                SELECT COUNT(*)
                FROM analysis_history h
                LEFT JOIN users u ON h.user_id = u.id
                WHERE u.id IS NULL
            """)

            orphan_count = cursor.fetchone()[0]

            if orphan_count != 0:
                raise RuntimeError(
                    "PostgreSQL foreign key verification failed"
                )

            log("[PASS] Foreign key relationships verified")

        # The connection context commits only after all checks pass.
        log("\n[PASS] PostgreSQL transaction committed")

    log("\n================================================")
    log(" MIGRATION COMPLETED SUCCESSFULLY")
    log("================================================")
    log("SQLite database preserved.")
    log("Application source files were not modified.")
    log("PostgreSQL records and IDs verified.")
    log("Next: inspect and update application database layer.")

    return 0


if __name__ == "__main__":
    try:
        sys.exit(migrate())
    except Exception as error:
        log(f"\n[MIGRATION FAILED] {error}")
        log("PostgreSQL transaction rolled back where applicable.")
        sys.exit(1)
'@

$PythonFile = Join-Path `
    $ProjectRoot `
    "codeforge_sqlite_to_neon.py"

Set-Content `
    -LiteralPath $PythonFile `
    -Value $PythonCode `
    -Encoding UTF8

Write-Host "[PASS] Python migration utility generated" -ForegroundColor Green

# ----------------------------------------------------
# 6. Execute migration inside Docker
# ----------------------------------------------------

Write-Host "`nSTEP 6: RUNNING DOCKER MIGRATION" -ForegroundColor Cyan

$DockerArgs = @(
    "run",
    "--rm",
    "--env-file",
    ".env",
    "--mount",
    "type=bind,source=$ProjectRoot,target=/workspace",
    "--workdir",
    "/workspace",
    "python:3.12-slim",
    "sh",
    "-lc",
    "python -m pip install --no-cache-dir 'psycopg[binary]' && python codeforge_sqlite_to_neon.py"
)

& docker @DockerArgs

if ($LASTEXITCODE -ne 0) {
    throw "Migration failed. Check the output above. SQLite and main.py remain preserved."
}

# ----------------------------------------------------
# 7. Final local file verification
# ----------------------------------------------------

Write-Host "`nSTEP 7: FINAL SAFETY CHECK" -ForegroundColor Cyan

foreach ($File in @("main.py", "codeforge.db", ".env")) {
    if (-not (Test-Path ".\$File")) {
        throw "Safety check failed: $File is missing."
    }

    Write-Host "[PASS] $File preserved" -ForegroundColor Green
}

Write-Host "`nBackup: $BackupDirectory" -ForegroundColor Cyan

Write-Host "`n====================================================" -ForegroundColor Green
Write-Host " MIGRATION SCRIPT FINISHED" -ForegroundColor Green
Write-Host "====================================================" -ForegroundColor Green
