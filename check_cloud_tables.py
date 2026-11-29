import urllib.request
import urllib.error
import json

def check_all():
    anon_key = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6InZldHRja3J3dWRubnZvYWx2am5vIiwicm9sZSI6ImFub24iLCJpYXQiOjE3OTMwMDkyNTIsImV4cCI6MjEwODU4NTI1Mn0.rDEb0UWfphz3S4Dt8N1ZkeCx3TIuBt2Gw4WKz1XPW_w"
    base_url = "https://vettckrwudnnvoalvjno.supabase.co/rest/v1"
    
    tables = [
        'approval_workflows', 'approval_decisions', 'rule_versions',
        'rule_test_suites', 'rule_test_cases', 'rule_test_runs',
        'rule_test_results', 'deployment_packages', 'deployment_targets',
        'deployment_records', 'rollback_records', 'audit_events',
        'notifications', 'escalation_policies'
    ]
    
    print("Checking Supabase Cloud (vettckrwudnnvoalvjno.supabase.co) Milestone 3 Tables:")
    for t in tables:
        url = f"{base_url}/{t}?select=*&limit=1"
        req = urllib.request.Request(url, headers={
            "apikey": anon_key,
            "Authorization": f"Bearer {anon_key}"
        })
        try:
            resp = urllib.request.urlopen(req, timeout=10)
            print(f"  [EXISTS] {t} -> HTTP {resp.status}")
        except urllib.error.HTTPError as e:
            print(f"  [STATUS {e.code}] {t} -> {e.reason}")
        except Exception as e:
            print(f"  [ERROR] {t} -> {e}")

if __name__ == '__main__':
    check_all()
