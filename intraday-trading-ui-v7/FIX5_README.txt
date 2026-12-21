Intraday Trading Lab V7 — Evaluator + AI Chat presentation Fix 5

This is an overlay ZIP for the existing V7 project. It does not create a new V7 version and does not include node_modules or a new Python environment.

INSTALL
1. Stop the currently running V7 backend.
2. Back up these four files from your existing project:
   backend\app\main.py
   frontend\src\app\app.component.html
   frontend\src\app\app.component.ts
   frontend\src\app\app.component.css
3. Extract this ZIP into the PARENT folder:
   C:\Users\HP USER\Desktop\UI\
   Allow it to replace the files under intraday-trading-ui-v7\.
4. Restart V7 using your existing launcher.
5. Open http://127.0.0.1:8000/api/build-info and verify build_id is:
   V7-AI-EVALUATOR-V2-CHAT-FORMATTING-FIX5
6. Open AI Chat and run the latest-day baseline comparison again.
7. Because previous evaluator artifacts used overlapping signals, they will show as STALE / Re-evaluation required. Open Trading Days and click “Evaluate all completed days” to run the new evaluator. This explicit run is required; asking AI Chat will not silently rerun evaluation.

WHAT CHANGED
- The evaluator skips a new signal for the same ticker while its prior five-minute forward observation is still open.
- The report shows average net return per accepted signal separately from the sum of signal returns.
- The sum of signal returns is explicitly NOT presented as a portfolio/account return. Portfolio return is not calculated because position sizing, capital allocation and cross-ticker portfolio constraints are not specified.
- Current-method evaluation artifacts are kept separate from legacy evidence. Before replacing an old active artifact during an explicit evaluation run, the old file is archived under parallel_evaluations\legacy_v1\.
- Candidate comparisons check whether their selected (ticker, timestamp) signal set is identical to V3.5.
- AI Chat renders daily comparisons as a structured report with status counts, a horizontally scrollable baseline table, readable status labels, signal-selection diagnostics and interpretation notes.
- Other AI Chat answers render basic Markdown headings, lists, bold text and inline code instead of a dense unformatted text block.
- V3.5's frozen rule is unchanged.

VERIFICATION LIMITS
Python compilation/import and focused synthetic evaluator tests passed. TypeScript syntax transpilation passed. A full Angular production build and live Windows/browser test were not run in this environment. The new daily results must be regenerated on your machine from your real eligible candle data before interpreting the updated statistics.
