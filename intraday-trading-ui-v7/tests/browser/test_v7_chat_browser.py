"""Real Chromium UI smoke test. Requires `pip install playwright` and Chromium."""
import os, subprocess, sys, time, threading, shutil
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
DIST = ROOT / "frontend" / "dist" / "intraday-trading-ui-v3" / "browser"
if not DIST.exists():
    DIST = ROOT / "frontend" / "dist" / "intraday-trading-ui-v3"



class QuietHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs): super().__init__(*args, directory=str(DIST), **kwargs)
    def log_message(self, *args): pass


def test_chat_ui_and_live_provider_diagnostic_control():
    server = ThreadingHTTPServer(("127.0.0.1", 0), QuietHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        with sync_playwright() as p:
            engine_name = os.getenv("V7_BROWSER", "chromium").lower()
            engine = {"chromium": p.chromium, "firefox": p.firefox, "webkit": p.webkit}.get(engine_name)
            if engine is None: raise ValueError(f"Unsupported V7_BROWSER: {engine_name}")
            launch_options = {"headless": True}
            if engine_name == "chromium":
                launch_options["args"] = ["--no-sandbox"]
                system_chromium = shutil.which("chromium") or shutil.which("chromium-browser")
                if system_chromium: launch_options["executable_path"] = system_chromium
            browser = engine.launch(**launch_options)
            page = browser.new_page(viewport={"width": 1365, "height": 900})
            # Mock only API traffic for deterministic UI coverage. Provider connectivity is tested separately against the real backend.
            def mock_api(route):
                url = route.request.url
                if url.endswith("/api/ai/status"):
                    route.fulfill(json={"configured": True, "provider": "openai", "model": "test-model"})
                elif url.endswith("/api/ai/changes"):
                    route.fulfill(json={"changes": []})
                elif url.endswith("/api/ai/provider/smoke-test"):
                    route.fulfill(json={"ok": True, "configured": True, "provider": "openai", "model": "test-model", "elapsed_ms": 28, "message": "Live provider request succeeded."})
                else:
                    route.fulfill(json={})
            page.route("**/api/**", mock_api)
            page.goto(base, wait_until="networkidle")
            page.get_by_role("button", name="💬 AI Chat").click()
            page.get_by_role("heading", name="Research-aware & agentic chat").wait_for()
            page.get_by_placeholder("Ask a research question or describe a research task…").fill("Smoke test question")
            assert page.get_by_role("button", name="Ask AI ↑").is_enabled()
            page.get_by_role("button", name="Test live AI connection").click()
            page.get_by_text("Live AI provider test passed").wait_for()
            page.get_by_text("Propose → review → approve → verify → rollback").wait_for()
            browser.close()
    finally:
        server.shutdown(); server.server_close()
