import urllib.request
import json

def check():
    url = "https://virtusa-agent.onrender.com/openapi.json"
    req = urllib.request.Request(url)
    try:
        resp = urllib.request.urlopen(req, timeout=15)
        data = json.loads(resp.read().decode())
        paths = list(data.get("paths", {}).keys())
        print(f"Total Live Paths: {len(paths)}")
        m3_endpoints = [
            "/approvals/workflows", "/approvals", "/approvals/{workflow_id}",
            "/approvals/{workflow_id}/action", "/rules/versions",
            "/rules/{rule_id}/versions", "/rules/{rule_id}/versions/compare",
            "/testing/suites", "/testing/generate-cases", "/testing/suites/{suite_id}/cases",
            "/testing/suites/{suite_id}/run", "/testing/runs", "/deployments/targets",
            "/deployments/packages/create", "/deployments/validate-readiness",
            "/deployments/deploy", "/deployments", "/deployments/{deployment_id}/rollback",
            "/audit/events", "/audit/export", "/notifications", "/notifications/{notification_id}/read"
        ]
        present = [ep for ep in m3_endpoints if ep in paths]
        print(f"Milestone 3 Endpoints Present on Live Render: {len(present)}/{len(m3_endpoints)}")
        if len(present) < len(m3_endpoints):
            print("Missing endpoints (Render may still be building latest commit 70a5a0d):")
            for ep in m3_endpoints:
                if ep not in paths:
                    print(f"  - {ep}")
    except Exception as e:
        print("Error checking Render OpenAPI:", e)

if __name__ == '__main__':
    check()
