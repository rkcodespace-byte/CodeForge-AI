import sqlite3
import psycopg
import os

sqlite = sqlite3.connect(
    "file:/data/codeforge.db?mode=ro",
    uri=True
)

tables = {
    "users": (
        ["id", "email", "password_hash", "password_salt", "created_at"],
        "id"
    ),
    "analysis_history": (
        ["id", "user_id", "feature", "summary", "created_at"],
        "id"
    ),
    "revoked_tokens": (
        ["jti", "expires_at", "revoked_at"],
        "jti"
    )
}

print("===== SQLITE vs NEON DATA COMPARISON =====")

all_match = True

with psycopg.connect(
    os.environ["DATABASE_URL"],
    sslmode="require",
    connect_timeout=15
) as pg:

    for table, (columns, primary_key) in tables.items():

        selected = ", ".join(columns)

        sqlite_rows = sqlite.execute(
            f"SELECT {selected} FROM {table} ORDER BY {primary_key}"
        ).fetchall()

        postgres_rows = pg.execute(
            f"SELECT {selected} FROM public.{table} ORDER BY {primary_key}"
        ).fetchall()

        sqlite_data = {row[0]: tuple(row) for row in sqlite_rows}
        postgres_data = {row[0]: tuple(row) for row in postgres_rows}

        same = sqlite_data == postgres_data

        print(f"\nTABLE: {table}")
        print(f"SQLite records: {len(sqlite_rows)}")
        print(f"Neon records: {len(postgres_rows)}")
        print(f"IDENTICAL DATA: {'YES' if same else 'NO'}")

        if not same:
            all_match = False
            print("SQLite-only keys:", len(set(sqlite_data) - set(postgres_data)))
            print("Neon-only keys:", len(set(postgres_data) - set(sqlite_data)))
            print(
                "Different records:",
                sum(
                    1 for key in set(sqlite_data) & set(postgres_data)
                    if sqlite_data[key] != postgres_data[key]
                )
            )

sqlite.close()

print("\n===== FINAL RESULT =====")
print("ALL RECORDS IDENTICAL:", "YES" if all_match else "NO")
