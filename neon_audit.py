import os
import psycopg

print("===== NEON DATABASE AUDIT =====")

with psycopg.connect(
    os.environ["DATABASE_URL"],
    sslmode="require",
    connect_timeout=15
) as connection:

    tables = connection.execute(
        """
        SELECT table_name
        FROM information_schema.tables
        WHERE table_schema = %s
        ORDER BY table_name
        """,
        ("public",)
    ).fetchall()

    print("NEON CONNECTION: SUCCESS")
    print("PUBLIC TABLES:", [row[0] for row in tables])

    for name in ("users", "analysis_history", "revoked_tokens"):

        exists = connection.execute(
            """
            SELECT EXISTS (
                SELECT 1
                FROM information_schema.tables
                WHERE table_schema = %s AND table_name = %s
            )
            """,
            ("public", name)
        ).fetchone()[0]

        if exists:
            count = connection.execute(
                f"SELECT COUNT(*) FROM public.{name}"
            ).fetchone()[0]

            print(f"{name} RECORDS: {count}")
        else:
            print(f"{name}: NOT CREATED")

print("===== AUDIT COMPLETE =====")
