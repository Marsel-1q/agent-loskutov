import psycopg
import sys

# URL from ENV_DEV
DB_HOST = "c-c9q76fhi8q5o8e3hj2he.rw.mdb.yandexcloud.net"
DB_PORT = 6432
DB_NAME = "assistant_loskutov"
DB_USER = "script-ai-agent-loskutov"
DB_PASS = "h43VDgsr9J4tQqS"
SSL_CERT = "certs/YandexInternalRootCA.crt"

print(f"--- Attempt 1: Connecting via Odyssey Pooler (Port {DB_PORT}) ---")
conn_info = f"host={DB_HOST} port={DB_PORT} dbname={DB_NAME} user={DB_USER} password={DB_PASS} sslmode=verify-full sslrootcert={SSL_CERT}"

try:
    with psycopg.connect(conn_info) as conn:
        print("✅ Pooler connection successful!")
except Exception as e:
    print(f"❌ Pooler connection failed: {e}")

print(f"\n--- Attempt 2: Connecting Direct to Postgres (Port 5432) ---")
DIRECT_PORT = 5432
conn_info_direct = f"host={DB_HOST} port={DIRECT_PORT} dbname={DB_NAME} user={DB_USER} password={DB_PASS} sslmode=verify-full sslrootcert={SSL_CERT}"

try:
    with psycopg.connect(conn_info_direct) as conn:
        print("✅ Direct connection successful!")
        with conn.cursor() as cur:
            cur.execute("SELECT version();")
            print(f"Server version: {cur.fetchone()[0]}")
except Exception as e:
    print(f"❌ Direct connection failed: {e}")
    sys.exit(1)
