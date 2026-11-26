"""Build an in-memory DuckDB database from the raw parquet files in Azure Blob Storage.
Nothing is written to disk: the tables are rebuilt from Azure on every call.

    from src.db.build import build
    con = build()
    weekly = con.sql("SELECT * FROM prices_weekly").df()

Usage (prints a per-ticker summary):
    uv run python -m src.db.build
"""

import duckdb

from src.storage.remote import list_raw, read_raw


def build() -> duckdb.DuckDBPyConnection:
    static_raw = read_raw("static_features.parquet")
    prices_raw = read_raw("prices_daily/*.parquet")
    fx_raw = read_raw("fx_daily/*.parquet")
    sectors_raw = read_raw("sectors/*.parquet") if list_raw("sectors/*.parquet") else None

    con = duckdb.connect()

    con.execute("""
        CREATE OR REPLACE TABLE etfs AS
        SELECT ticker, name, asset_class, region, replication, currency, dist_policy,
               CAST(inception_date AS DATE) AS inception_date, CAST(start_date AS DATE) AS start_date
        FROM static_raw
    """)

    con.execute("""
        CREATE OR REPLACE TABLE prices_daily AS
        SELECT p.symbol AS ticker, CAST(p.date AS DATE) AS date, p.open, p.high, p.low, p.close, p.volume,
               p.dividends, CAST(p.ingested_on AS DATE) AS ingested_on
        FROM prices_raw p
        JOIN etfs e ON e.ticker = p.symbol
        WHERE e.start_date IS NULL OR CAST(p.date AS DATE) >= e.start_date
    """)

    con.execute("""
        CREATE OR REPLACE TABLE fx_daily AS
        SELECT substr(symbol, 4, 3) AS currency, CAST(date AS DATE) AS date, close AS ccy_per_eur,
               CAST(ingested_on AS DATE) AS ingested_on
        FROM fx_raw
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
    if sectors_raw is not None:
        con.execute("""
            CREATE OR REPLACE TABLE sector_weights AS
            SELECT ticker, sector, weight, CAST(as_of AS DATE) AS as_of
            FROM sectors_raw
        """)

    return con


def main():
    con = build()
    print(con.sql("""
        SELECT ticker, currency, count(*) AS weeks, min(week_start) AS first_week, max(week_start) AS last_week,
               count(*) FILTER (WHERE close_eur IS NULL) AS weeks_without_eur
        FROM prices_weekly GROUP BY ALL ORDER BY ticker
    """))


if __name__ == "__main__":
    main()
