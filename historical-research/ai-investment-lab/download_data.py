import os
import yfinance as yf

TICKERS = {
    # India
    "RELIANCE.NS": "RELIANCE",
    "HDFCBANK.NS": "HDFCBANK",
    "ICICIBANK.NS": "ICICIBANK",
    "SBIN.NS": "SBIN",
    "INFY.NS": "INFY",
    "TCS.NS": "TCS",
    "BHARTIARTL.NS": "BHARTIARTL",
    "LT.NS": "LT",
    "ITC.NS": "ITC",
    "AXISBANK.NS": "AXISBANK",
    "KOTAKBANK.NS": "KOTAKBANK",
    "SUNPHARMA.NS": "SUNPHARMA",
    "TATAMOTORS.NS": "TATAMOTORS",
    "BAJFINANCE.NS": "BAJFINANCE",
    "ASIANPAINT.NS": "ASIANPAINT",

    # US
    "AAPL": "AAPL",
    "MSFT": "MSFT",
    "NVDA": "NVDA",
    "AMZN": "AMZN",
    "GOOGL": "GOOGL",
    "META": "META",
    "TSLA": "TSLA",
    "JPM": "JPM",
    "V": "V",
    "AVGO": "AVGO",
    "LLY": "LLY",
    "BRK-B": "BRK-B",

    # Benchmarks
    "^NSEI": "NIFTY50",
    "^GSPC": "SP500",
}

DATA_DIR = "data"
os.makedirs(DATA_DIR, exist_ok=True)


def download_ticker(ticker, filename):
    print(f"Downloading {ticker}...")

    try:
        df = yf.download(
            ticker,
            period="10y",
            interval="1d",
            auto_adjust=False,
            progress=False,
        )

        if df.empty:
            print(f"  WARNING: No data returned for {ticker}")
            return

        # Handle yfinance multi-level columns
        if hasattr(df.columns, "levels"):
            df.columns = df.columns.get_level_values(0)

        df = df.reset_index()

        required = [
            "Date",
            "Open",
            "High",
            "Low",
            "Close",
            "Volume",
        ]

        missing = [c for c in required if c not in df.columns]

        if missing:
            print(f"  ERROR: Missing columns for {ticker}: {missing}")
            return

        df = df[required].copy()

        df["Date"] = df["Date"].dt.tz_localize(None)

        df = df.dropna(subset=["Open", "High", "Low", "Close"])
        df = df.drop_duplicates(subset=["Date"])
        df = df.sort_values("Date")

        path = os.path.join(DATA_DIR, f"{filename}.csv")
        df.to_csv(path, index=False)

        print(
            f"  Saved {len(df):,} rows "
            f"({df['Date'].min().date()} → {df['Date'].max().date()})"
        )

    except Exception as e:
        print(f"  ERROR downloading {ticker}: {e}")


def main():
    print("=" * 60)
    print("AI INVESTMENT LAB - HISTORICAL DATA DOWNLOAD")
    print("=" * 60)
    print()

    for ticker, filename in TICKERS.items():
        download_ticker(ticker, filename)

    print()
    print("=" * 60)
    print("DOWNLOAD COMPLETE")
    print("=" * 60)


if __name__ == "__main__":
    main()