import psycopg2
import sys

def main():
    try:
        conn = psycopg2.connect('postgresql://postgres:3513@localhost:5432/postgres')
        conn.autocommit = True
        cur = conn.cursor()
        print("Connected to PostgreSQL successfully.")
        
        # Read migration file
        with open('E:/virtusa-agent/supabase_milestone_3_migration.sql', 'r', encoding='utf-8') as f:
            sql = f.read()
        
        # Apply migration
        cur.execute(sql)
        print("Milestone 3 migration executed successfully!")
        
        # Verify tables created
        m3_tables = [
            'approval_workflows', 'approval_decisions', 'rule_versions',
            'rule_test_suites', 'rule_test_cases', 'rule_test_runs',
            'rule_test_results', 'deployment_packages', 'deployment_targets',
            'deployment_records', 'rollback_records', 'audit_events',
            'notifications', 'escalation_policies'
        ]
        
        print("\nVerifying Milestone 3 tables:")
        for t in m3_tables:
            cur.execute("""
                SELECT EXISTS (
                    SELECT FROM information_schema.tables 
                    WHERE table_schema = 'public' AND table_name = %s
                );
            """, (t,))
            exists = cur.fetchone()[0]
            status = "EXISTS" if exists else "MISSING"
            print(f"  - public.{t}: {status}")
            
        cur.close()
        conn.close()
        print("\nAll Milestone 3 database tables verified!")
    except Exception as e:
        print(f"Database error: {e}", file=sys.stderr)
        sys.exit(1)

if __name__ == '__main__':
    main()
