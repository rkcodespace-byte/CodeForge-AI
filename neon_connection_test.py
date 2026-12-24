import main
import psycopg

print("===== NEON POSTGRESQL TEST =====")

connection = psycopg.connect(
    main.DATABASE_URL,
    hostaddr="3.16.87.116",
    sslmode="require",
    connect_timeout=10,
    row_factory=psycopg.rows.dict_row
)

print("POSTGRESQL CONNECTION: SUCCESS")

print(
    "DATABASE:",
    connection.execute(
        "SELECT current_database() AS name"
    ).fetchone()["name"]
)

print(
    "VERSION:",
    connection.execute(
        "SELECT version() AS version"
    ).fetchone()["version"]
)

tables = connection.execute(
    "SELECT tablename FROM pg_tables "
    "WHERE schemaname = %s ORDER BY tablename",
    ("public",)
).fetchall()

print("TABLES:", tables)

connection.close()

print("CONNECTION CLOSED: SUCCESS")
