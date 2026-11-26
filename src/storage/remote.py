"""Read and write the raw parquet files directly in Azure Blob Storage (container `etf-data`, prefix `raw/`).

Credentials come from .env (see .env.example): AZURE_STORAGE_ACCOUNT, AZURE_STORAGE_SAS_TOKEN
and optionally AZURE_STORAGE_CONTAINER (default: etf-data).

    from src.storage.remote import read_raw
    prices = read_raw("prices_daily/*.parquet")
"""

import os
from functools import cache

import pandas as pd
from adlfs import AzureBlobFileSystem
from dotenv import load_dotenv

RAW_PREFIX = "raw/"


@cache
def _fs() -> tuple[AzureBlobFileSystem, str]:
    load_dotenv()
    account = os.environ.get("AZURE_STORAGE_ACCOUNT")
    sas = os.environ.get("AZURE_STORAGE_SAS_TOKEN", "").lstrip("?")
    if not account or not sas:
        raise SystemExit("Set AZURE_STORAGE_ACCOUNT and AZURE_STORAGE_SAS_TOKEN in .env (see .env.example).")
    container = os.environ.get("AZURE_STORAGE_CONTAINER", "etf-data")
    return AzureBlobFileSystem(account_name=account, sas_token=sas), f"{container}/{RAW_PREFIX}"


def list_raw(pattern: str = "**/*.parquet") -> list[str]:
    """Paths relative to raw/ matching the glob pattern."""
    fs, root = _fs()
    return sorted(p.removeprefix(root) for p in fs.glob(root + pattern))


def read_raw(pattern: str) -> pd.DataFrame:
    """Read every parquet file under raw/ matching the glob pattern into one DataFrame."""
    fs, root = _fs()
    paths = list_raw(pattern)
    if not paths:
        raise FileNotFoundError(f"No blob matches raw/{pattern}")
    frames = []
    for path in paths:
        with fs.open(root + path, "rb") as f:
            frames.append(pd.read_parquet(f))
    return pd.concat(frames, ignore_index=True)


def write_raw(df: pd.DataFrame, path: str) -> None:
    """Write df as parquet to raw/<path>, overwriting it."""
    fs, root = _fs()
    with fs.open(root + path, "wb") as f:
        df.to_parquet(f, index=False)


def delete_raw(path: str) -> None:
    fs, root = _fs()
    fs.rm(root + path)
