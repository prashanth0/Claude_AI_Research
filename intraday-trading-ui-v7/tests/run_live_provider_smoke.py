"""Call the real V7 provider smoke-test endpoint. Requires a running backend and configured provider key."""
import json, os, sys, urllib.request, urllib.error
base = os.getenv("V7_API_BASE", "http://127.0.0.1:8000/api").rstrip("/")
req = urllib.request.Request(base + "/ai/provider/smoke-test", data=b"{}", headers={"Content-Type":"application/json"}, method="POST")
try:
    with urllib.request.urlopen(req, timeout=45) as response:
        result = json.loads(response.read().decode("utf-8"))
except Exception as exc:
    print(f"LIVE PROVIDER SMOKE TEST COULD NOT RUN: {type(exc).__name__}: {exc}")
    sys.exit(2)
print(json.dumps(result, indent=2))
if not result.get("ok"):
    sys.exit(1)
