import psycopg2

def main():
    conn = psycopg2.connect('postgresql://postgres:3513@localhost:5432/postgres')
    cur = conn.cursor()
    cur.execute("CREATE SCHEMA IF NOT EXISTS auth;")
    cur.execute("""
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
                CREATE ROLE anon;
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
                CREATE ROLE authenticated;
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
                CREATE ROLE service_role;
            END IF;
        END $$;
    """)
    cur.execute("""
        CREATE OR REPLACE FUNCTION auth.jwt() RETURNS jsonb LANGUAGE sql AS $$
            SELECT '{"role": "service_role"}'::jsonb;
        $$;
    """)
    with open('e:/cidan/cidan/supabase_schema.sql', 'r', encoding='utf-8') as f:
        sql = f.read()
    cur.execute(sql)
    conn.commit()
    print("Schema successfully applied to local PostgreSQL!")
    cur.close()
    conn.close()

if __name__ == '__main__':
    main()
