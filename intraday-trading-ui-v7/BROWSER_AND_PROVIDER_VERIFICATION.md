# Browser and live AI provider verification

## Implemented

- `POST /api/ai/provider/smoke-test` makes one minimal real request to the selected configured provider. It reports provider, model, latency and a redacted diagnostic; raw SDK exception strings and API keys are not returned.
- The Angular AI Chat view has a **Test live AI connection** control and displays pass/fail status and a safe diagnostic.
- `tests/test_provider_smoke.py` tests success, unconfigured state and exception redaction using mocked provider calls.
- `tests/browser/test_v7_chat_browser.py` launches a real browser against the production-built Angular app, mocks API responses, and checks chat rendering, input interaction, provider-test result rendering, and change-workbench visibility.
- `tests/run_live_provider_smoke.py` performs a real provider request through a running backend. It requires a configured API key and may consume a small amount of quota.
- `.github/workflows/v7-browser-provider-checks.yml` does a clean `npm ci`, production build and browser test in Chromium, Firefox and WebKit on a network-enabled GitHub runner.

## Validation run in this environment

- Python backend syntax: PASS.
- Focused agent/change/provider tests: **35 passed**.
- Angular production build: **PASS** using the same-version `esbuild-wasm` fallback because the supplied dependency tree was Windows-specific and the npm registry could not be reached from this environment.
- Browser automation: **BLOCKED BY ENVIRONMENT POLICY**. Playwright can launch the installed system Chromium, but navigation to both local HTTP and `file://` pages is blocked with `ERR_BLOCKED_BY_ADMINISTRATOR`. This is not reported as a passing browser test. The checked-in GitHub Actions workflow runs the browser tests in an unrestricted hosted runner, but it has not been executed from this workspace.
- Live provider request: **NOT RUN** because neither `OPENAI_API_KEY` nor `GEMINI_API_KEY` is configured in this environment. The endpoint behavior was tested with mocked provider calls only.

## Run in a network-enabled CI runner

The GitHub Actions workflow runs `npm ci`, `npm run build`, installs Playwright browsers and runs `tests/browser/test_v7_chat_browser.py` for Chromium, Firefox and WebKit. Review its results before claiming cross-browser compatibility.

## Run a real provider check on a local backend

With the selected provider API key configured in the backend environment and the backend running:

```bash
python tests/run_live_provider_smoke.py
```

A successful smoke test verifies one minimal request for the selected model/key; it does not prove every chat, tool-calling, long-context, fallback-model or agent workflow. The endpoint sends one provider request and can incur a small charge. Keep the backend local until authentication and authorization are enabled.
