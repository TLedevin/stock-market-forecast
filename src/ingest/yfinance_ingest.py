"""Fetch daily adjusted prices, EUR FX rates and sector breakdowns for the ETF universe via yfinance.

Daily bars are resampled to calendar weeks in src.db.build: Yahoo's own weekly bars are
anchored on each ticker's first trading day, so they don't share week boundaries across tickers.

Usage:
    uv run python -m src.ingest.yfinance_ingest --universe configs/etf_universe.yaml --out data/raw --delay 2.0
"""

import argparse
import time
from datetime import date
from pathlib import Path

import pandas as pd
import yaml
import yfinance as yf


def load_universe(path: str) -> list[dict]:
    with open(path) as f:
        return yaml.safe_load(f)["etfs"]


def fetch_daily(symbol: str) -> pd.DataFrame:
    hist = yf.Ticker(symbol).history(period="max", interval="1d", auto_adjust=True)
    hist = hist.reset_index().rename(columns=str.lower)
    hist["date"] = hist["date"].dt.tz_localize(None).dt.normalize()
    hist = hist[["date", "open", "high", "low", "close", "volume", "dividends"]]
    hist["symbol"] = symbol
    hist["ingested_on"] = pd.Timestamp(date.today())
    return hist


def fetch_sector_weights(ticker: str) -> pd.DataFrame | None:
    sector_weightings = getattr(yf.Ticker(ticker).funds_data, "sector_weightings", None)
    if not sector_weightings:
        return None
    df = pd.DataFrame(sector_weightings.items(), columns=["sector", "weight"])
    df["ticker"] = ticker
    df["as_of"] = pd.Timestamp(date.today())
    return df


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--universe", default="configs/etf_universe.yaml")
    parser.add_argument("--out", default="data/raw")
    parser.add_argument("--delay", type=float, default=2.0, help="seconds between Yahoo calls")
    args = parser.parse_args()

    out_dir = Path(args.out)
    for sub in ("prices_daily", "fx_daily", "sectors"):
        (out_dir / sub).mkdir(parents=True, exist_ok=True)

    etfs = load_universe(args.universe)
    pd.DataFrame(etfs).to_parquet(out_dir / "static_features.parquet", index=False)

    # EUR is the reference currency: fetch EUR<CCY>=X (units of CCY per 1 EUR) for every other listing currency.
    for ccy in sorted({e["currency"] for e in etfs} - {"EUR"}):
        fx = fetch_daily(f"EUR{ccy}=X")
        fx.to_parquet(out_dir / "fx_daily" / f"EUR{ccy}.parquet", index=False)
        print(f"fx EUR{ccy}: {len(fx)} daily rows, {fx['date'].min().date()} -> {fx['date'].max().date()}")
        time.sleep(args.delay)

    for i, etf in enumerate(etfs):
        ticker = etf["ticker"]
        print(f"[{i + 1}/{len(etfs)}] {ticker}")

        prices = fetch_daily(ticker)
        prices.to_parquet(out_dir / "prices_daily" / f"{ticker}.parquet", index=False)
        print(f"  prices: {len(prices)} daily rows, {prices['date'].min().date()} -> {prices['date'].max().date()}")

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
