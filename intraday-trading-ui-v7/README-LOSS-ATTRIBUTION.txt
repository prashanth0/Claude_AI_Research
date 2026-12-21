V7 READ-ONLY V3.5 LOSS ATTRIBUTION API PATCH

What this adds
- GET /api/evaluation/loss-attribution?day=YYYY-MM-DD&baseline_id=V3.5
- Reads existing stored signal-level evaluation JSON only.
- Returns summary plus breakdowns by ticker, 15-minute entry-time bucket, and context source.
- Does NOT run evaluation, alter the frozen V3.5 rule, edit existing evaluation artifacts, or place orders.

Install
1. Stop the V7 backend.
2. Back up: backend\app\main.py
3. Extract this ZIP into the V7 project root, preserving folders. It replaces backend\app\main.py.
4. Start the backend the same way you normally do.
5. Open: http://127.0.0.1:8000/api/evaluation/loss-attribution?day=2026-10-09&baseline_id=V3.5

If no stored signal-level artifact exists for the selected day, the endpoint returns HTTP 404 and does not trigger a rerun.

Interpretation cautions
- Return sums are signal-sample statistics, not portfolio returns.
- Current evaluator's configured round-trip cost is deducted; slippage is not modeled by default.
- Grouping is descriptive attribution, not proof of causal drivers or repeatable profitability.
