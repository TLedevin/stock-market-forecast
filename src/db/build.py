"""Build the local DuckDB working copy from the raw parquet files.

Usage:
    uv run python -m src.db.build --raw data/raw --db data/etf.duckdb
"""

import argparse
from pathlib import Path

import duckdb


def build(raw: Path, db_path: Path) -> None:
    raw = raw.as_posix()
    db_path.unlink(missing_ok=True)
    con = duckdb.connect(str(db_path))

    con.execute(f"""
        CREATE OR REPLACE TABLE etfs AS
        SELECT ticker, name, asset_class, region, replication, currency, dist_policy,
               CAST(inception_date AS DATE) AS inception_date
        FROM read_parquet('{raw}/static_features.parquet')
    """)

    con.execute(f"""
        CREATE OR REPLACE TABLE prices_daily AS
        SELECT symbol AS ticker, CAST(date AS DATE) AS date, open, high, low, close, volume, dividends,
               CAST(ingested_on AS DATE) AS ingested_on
        FROM read_parquet('{raw}/prices_daily/*.parquet')
    """)

    con.execute(f"""
        CREATE OR REPLACE TABLE fx_daily AS
        SELECT substr(symbol, 4, 3) AS currency, CAST(date AS DATE) AS date, close AS ccy_per_eur,
               CAST(ingested_on AS DATE) AS ingested_on
        FROM read_parquet('{raw}/fx_daily/*.parquet')
    """)

    # Weeks run Monday-Sunday; the weekly close is the last trading day's close. The week still in
    # progress at ingestion time is dropped (complete once its Friday has closed, i.e. by Saturday).
    # FX is the latest rate on or before that close (Yahoo's FX has holes, e.g. Aug 2008), max 21 days old.
    con.execute("""
        CREATE OR REPLACE TABLE prices_weekly AS
        WITH w AS (
            SELECT p.ticker, e.currency, CAST(date_trunc('week', p.date) AS DATE) AS week_start,
                   arg_min(p.open, p.date) AS open, max(p.high) AS high, min(p.low) AS low,
                   arg_max(p.close, p.date) AS close, sum(p.volume) AS volume, sum(p.dividends) AS dividends,
                   max(p.date) AS last_trading_day, count(*) AS n_trading_days,
                   max(p.ingested_on) AS ingested_on
            FROM prices_daily p
            JOIN etfs e USING (ticker)
            GROUP BY ALL
        )
        SELECT w.ticker, w.week_start, w.week_start + 4 AS week_end, w.last_trading_day, w.n_trading_days,
               w.currency, w.open, w.high, w.low, w.close, w.volume, w.dividends,
               CASE WHEN w.currency = 'EUR' THEN 0 ELSE w.last_trading_day - fx.date END AS fx_lag_days,
               CASE WHEN w.currency = 'EUR' THEN w.close
                    WHEN w.last_trading_day - fx.date <= 21 THEN w.close / fx.ccy_per_eur END AS close_eur
        FROM w
        ASOF LEFT JOIN fx_daily fx ON fx.currency = w.currency AND fx.date <= w.last_trading_day
        WHERE w.week_start + 5 <= w.ingested_on
        ORDER BY w.ticker, w.week_start
    """)

    # Current snapshot only (yfinance has no history): joining it onto past weeks leaks today's composition.
    sector_files = list(Path(raw, "sectors").glob("*.parquet"))
    if sector_files:
        con.execute(f"""
            CREATE OR REPLACE TABLE sector_weights AS
            SELECT ticker, sector, weight, CAST(as_of AS DATE) AS as_of
            FROM read_parquet('{raw}/sectors/*.parquet')
        """)

    print(con.sql("""
        SELECT ticker, currency, count(*) AS weeks, min(week_start) AS first_week, max(week_start) AS last_week,
               count(*) FILTER (WHERE close_eur IS NULL) AS weeks_without_eur
        FROM prices_weekly GROUP BY ALL ORDER BY ticker
    """))
    con.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--raw", default="data/raw", type=Path)
    parser.add_argument("--db", default="data/etf.duckdb", type=Path)
    args = parser.parse_args()
    args.db.parent.mkdir(parents=True, exist_ok=True)
    build(args.raw, args.db)


if __name__ == "__main__":
    main()
