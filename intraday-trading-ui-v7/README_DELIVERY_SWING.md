# Delivery / Swing V7 Integration

The Delivery / Swing UI runs the existing daily research pipeline without changing its research rules.

Working directory:
`C:\Users\HP USER\Desktop\ai-investment-lab-recovery`

Python:
`C:\Users\HP USER\ai-investment-lab\.venv\Scripts\python.exe`

Pipeline:
1. `v136_market_data_incremental\\run_v136.py`
2. `v136_market_data_incremental\\validate_v136.py`
3. `v135_prospective_tracker\\run_v135.py`
4. `v135_prospective_tracker\\validate_v135.py`

The API uses absolute script paths and `shell=False`, with a 1-hour timeout per stage. It validates that expected report files exist before marking a stage successful.

Diagnostics:
`scripts\\check_delivery_api.bat`

The agent may retry safe execution/environment failures, but it does not modify frozen research decisions or validation criteria.
