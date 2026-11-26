"""Fetch weekly adjusted prices (+ sector breakdown) for the ETF universe via yfinance.

Usage:
    python -m src.ingest.yfinance_ingest --universe configs/etf_universe.yaml --out data/raw --delay 2.0
"""

import argparse
import time
from pathlib import Path

import pandas as pd
import yaml
import yfinance as yf


def load_universe(path: str) -> list[dict]:
    with open(path) as f:
        return yaml.safe_load(f)["etfs"]


def fetch_prices(ticker: str) -> pd.DataFrame:
    hist = yf.Ticker(ticker).history(period="max", interval="1wk", auto_adjust=True)
    hist.index.name = "date"
    hist["ticker"] = ticker
    return hist.reset_index()


def fetch_fx(pair: str = "EURUSD=X") -> pd.DataFrame:
    """Weekly FX history, e.g. 'EURUSD=X' = units of USD per 1 EUR."""
    hist = yf.Ticker(pair).history(period="max", interval="1wk", auto_adjust=True)
    hist.index.name = "date"
    hist["pair"] = pair
    return hist.reset_index()


def fetch_sector_weights(ticker: str) -> pd.DataFrame | None:
    funds_data = yf.Ticker(ticker).funds_data
    sector_weightings = getattr(funds_data, "sector_weightings", None)
    if not sector_weightings:
        return None
    df = pd.DataFrame(sector_weightings.items(), columns=["sector", "weight"])
    df["ticker"] = ticker
    return df


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--universe", default="configs/etf_universe.yaml")
    parser.add_argument("--out", default="data/raw")
    parser.add_argument("--delay", type=float, default=2.0, help="seconds between tickers")
    args = parser.parse_args()

    out_dir = Path(args.out)
    (out_dir / "prices").mkdir(parents=True, exist_ok=True)
    (out_dir / "sectors").mkdir(parents=True, exist_ok=True)
    (out_dir / "fx").mkdir(parents=True, exist_ok=True)

    etfs = load_universe(args.universe)
    static_features = pd.DataFrame(etfs)
    static_features.to_parquet(out_dir / "static_features.parquet", index=False)

    # EUR is the reference currency for pooling; fetch FX for any other
    # currency present in the universe so prices can be converted later.
    other_currencies = {e["currency"] for e in etfs} - {"EUR"}
    for ccy in other_currencies:
        fx = fetch_fx(f"EUR{ccy}=X")
        fx.to_parquet(out_dir / "fx" / f"EUR{ccy}.parquet", index=False)
        print(f"fx EUR{ccy}: {len(fx)} weekly rows, {fx['date'].min()} -> {fx['date'].max()}")
        time.sleep(args.delay)

    for i, etf in enumerate(etfs):
        ticker = etf["ticker"]
        print(f"[{i + 1}/{len(etfs)}] {ticker}")

        prices = fetch_prices(ticker)
        prices.to_parquet(out_dir / "prices" / f"{ticker}.parquet", index=False)
        print(f"  prices: {len(prices)} weekly rows, {prices['date'].min()} -> {prices['date'].max()}")

        sectors = fetch_sector_weights(ticker)
        if sectors is not None:
            sectors.to_parquet(out_dir / "sectors" / f"{ticker}.parquet", index=False)
            print(f"  sectors: {len(sectors)} rows")
        else:
            print("  sectors: none available")

        if i < len(etfs) - 1:
            time.sleep(args.delay)


if __name__ == "__main__":
    main()
