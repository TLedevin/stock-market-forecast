# stock-market-forecast

Forecast the expected return and 75% / 95% intervals of a panel of ETFs at 1 week, ~1 month and ~1 year, with a custom neural network (LSTM/Transformer) trained on weekly data pooled across ETFs.

## Setup

Requires [uv](https://docs.astral.sh/uv/).

```powershell
uv sync                      # creates .venv (Python 3.12) with all deps, incl. dev/notebook ones
copy .env.example .env       # then fill in the Azure account name + SAS token
```

`.env` holds `AZURE_STORAGE_ACCOUNT`, `AZURE_STORAGE_SAS_TOKEN` (container-scoped, `racwdl`) and `AZURE_STORAGE_CONTAINER` (default `etf-data`). It is gitignored.

Run every command from the repo root, either with `uv run python ...` or plain `python ...` once `.venv` is activated.

## Pipeline

All data lives in Azure Blob (`etf-data/raw/`); nothing is stored locally. Every step reads from Azure, so it needs network access and a filled-in `.env`.

| Step | Command | Input -> output | Status |
|---|---|---|---|
| 1. Ingestion | `uv run python -m src.ingest.yfinance_ingest` | Yahoo Finance -> blob `raw/` | done |
| 2. Database build | `from src.db.build import build` (in code) | blob `raw/` -> in-memory DuckDB | done |
| 3. Preprocessing | — | weekly prices -> features + 1w/1m/1y targets | planned |
| 4. Training | — | features -> model checkpoints | planned |
| 5. Evaluation / post-processing | — | walk-forward backtest, interval calibration, forecasts | planned |

`build()` downloads the raw files and returns an in-memory DuckDB connection with the cleaned tables (a few seconds for the current universe):

```python
from src.db.build import build
con = build()
weekly = con.sql("SELECT * FROM prices_weekly").df()
```

`uv run python -m src.db.build` does the same and prints a per-ticker summary, as a quick check.

### Fresh session (data already in Azure)

```powershell
uv sync
```

### Refresh the data

```powershell
uv run python -m src.ingest.yfinance_ingest   # re-downloads full history for every ETF, overwrites blobs
```

Ingestion options: `--universe <yaml>` (default `configs/etf_universe.yaml`) and `--delay <seconds>` between Yahoo calls (default 2; keep it when the universe grows, Yahoo blocks IPs that call too fast).

### Add or remove an ETF

Edit `configs/etf_universe.yaml` (ticker as on Yahoo, e.g. `CW8.PA`, plus its static features), then refresh the data. Ingestion deletes the blobs of any ETF no longer in the config.

## Exploration

Notebooks in `notebooks/` read the parquet files straight from Azure into memory (`src.storage.remote.read_raw`) and plot with Plotly. Open them in VS Code with the `.venv` kernel.

- `01_explore_raw.ipynb`: coverage, rebased prices, weekly return stats, rolling volatility, pairwise correlations, EUR/USD, sector weights.

## Data

**Raw (Azure Blob `etf-data/raw/`, source of truth)**
- `prices_daily/<ticker>.parquet`: daily adjusted OHLCV (dividends reinvested), listing currency.
- `fx_daily/EUR<CCY>.parquet`: units of CCY per 1 EUR.
- `sectors/<ticker>.parquet`: sector weights, current snapshot only.
- `static_features.parquet`: copy of the universe config.

**DuckDB (in memory, built by `src.db.build.build()`)**
- `etfs`: one row per ETF with its static features.
- `prices_daily`, `fx_daily`: raw data as tables.
- `prices_weekly`: Monday-Sunday weeks, close of the last trading day, unfinished week dropped; `close_eur` uses the latest FX rate on or before that close (max 21 days old, age in `fx_lag_days`). `close_eur` is null for USD ETFs before Dec 2003 (no EUR/USD history on Yahoo).
- `sector_weights`: snapshot; do not join onto past weeks as a feature (look-ahead).

## Repo layout

```
configs/etf_universe.yaml    ETF universe + static features
src/ingest/                  Yahoo Finance download -> Azure
src/db/                      in-memory DuckDB build from Azure
src/storage/remote.py        Azure Blob read/write/delete (credentials from .env)
notebooks/                   exploration
```
