from pathlib import Path
from src.portfolio_v15 import run_v15

if __name__ == '__main__':
    root = Path(__file__).resolve().parent
    print('=== AI INVESTMENT LAB V1.5 PORTFOLIO RUNNER ===')
    print(f'RUNNER: {root / "run_v15_portfolio.py"}')
    print('This is the portfolio-complete runner; lifecycle diagnostics alone are not success.')
    run_v15(root)
