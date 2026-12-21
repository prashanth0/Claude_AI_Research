from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parent
TARGET = ROOT / "v135_prospective_tracker" / "run_v135.py"

if not TARGET.exists():
    raise FileNotFoundError(f"Missing: {TARGET}")

src = TARGET.read_text(encoding="utf-8")

old = """def market_sessions(market, price_map, cache):
    # Prefer the frozen benchmark files copied into the recovery root.
    candidates = ['NIFTY50.csv','NIFTY_50.csv'] if market=='India' else ['SP500.csv','S&P500.csv','SP_500.csv']
    for name in candidates:
        p=ROOT/name
        if p.exists():
            s=load_prices(p)
            if s is not None: return s[s.index>DECISION].index
    # Fallback: union of available ticker dates for the market's frozen selections.
    return None
"""

new = """def market_sessions(market, price_map, cache):
    # V1.35.1:
    # Prefer a benchmark file if present in the recovery root.
    # Otherwise derive the observable post-decision session calendar from
    # the frozen Sep-15 selections for THIS market only.
    # This is a maturity diagnostic; it does not alter frozen decisions.
    candidates = ['NIFTY50.csv','NIFTY_50.csv'] if market=='India' else ['SP500.csv','S&P500.csv','SP_500.csv']
    for name in candidates:
        p=ROOT/name
        if p.exists():
            s=load_prices(p)
            if s is not None:
                return s[s.index > DECISION].index

    dates = set()

    # Use the already-frozen V1.32 selections. Union their observed dates
    # after the decision date. This keeps India and US calendars separate
    # without introducing any new selection or market-membership logic.
    try:
        frozen = pd.read_csv(DECISION_DIR / 'v132_sep15_decision.csv')
        frozen['decision_date'] = pd.to_datetime(frozen['decision_date'], errors='coerce')
        frozen = frozen[
            (frozen['decision_date'] == DECISION) &
            (frozen['market'].astype(str) == str(market))
        ]

        selected = []
        for col in ['baseline_selected', 'balanced_selected']:
            if col in frozen.columns:
                for value in frozen[col].dropna().tolist():
                    selected.extend(parse_selected(value))

        for ticker in selected:
            k = canon(ticker)
            p = price_map.get(k)
            if k not in cache:
                cache[k] = load_prices(p) if p else None
            s = cache[k]
            if s is not None and len(s):
                dates.update(s[s.index > DECISION].index.tolist())
    except Exception:
        pass

    return pd.DatetimeIndex(sorted(dates))
"""

if old not in src:
    raise RuntimeError("Expected V1.35 market_sessions block was not found; no changes made.")

backup = TARGET.with_suffix(".py.v1350_backup")
if not backup.exists():
    shutil.copy2(TARGET, backup)

TARGET.write_text(src.replace(old, new), encoding="utf-8")
print("Patched:", TARGET)
print("Backup:", backup)
