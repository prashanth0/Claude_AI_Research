V7 Fix 6 — escaped-newline and legacy chat formatting fallback

This is a replacement ZIP for the existing V7 folder. It keeps the same V7 folder structure and includes the Fix 5 backend evaluator/structured response changes plus a more defensive chat renderer.

INSTALL
1. Stop the V7 backend and Angular frontend.
2. Back up these four files from your existing V7 folder:
   backend\app\main.py
   frontend\src\app\app.component.html
   frontend\src\app\app.component.ts
   frontend\src\app\app.component.css
3. Extract this ZIP into:
   C:\Users\HP USER\Desktop\UI\
   Allow replacement of files inside the existing intraday-trading-ui-v7 folder. Do not extract into a nested second intraday-trading-ui-v7 folder.
4. Start the app with your existing launcher. If the launcher does not restart the Angular dev server, restart it too so the updated frontend TypeScript is compiled.
5. Open http://127.0.0.1:8000/api/build-info. It MUST show:
   V7-AI-EVALUATOR-V2-CHAT-FORMATTING-FIX5
   (Fix 6 is a UI formatting fallback, so the backend evaluator build ID remains Fix 5.)
6. Hard-refresh the browser with Ctrl+F5, then ask the daily comparison question again.
7. In Trading Days, click “Evaluate all completed days” to refresh old evaluation artifacts using the current evaluator.

WHAT THIS FIXES
- Converts literal backslash-n sequences into actual line breaks before formatting.
- Converts the legacy bullet glyph into real HTML list items.
- Gives the daily comparison title, summary, status counts and baseline list clearer hierarchy.
- Uses the structured daily-comparison table when the backend supplies structured presentation data.
- Keeps the non-overlapping evaluator changes from Fix 5.

IMPORTANT
If /api/build-info does not show the build ID above, the patched backend was not installed/restarted or a different backend process is serving port 8000. The chat UI fallback can improve readability, but it cannot make stale evaluator metrics valid. Re-evaluate completed days before relying on results. Research/paper evidence only, not a live-trading recommendation.
