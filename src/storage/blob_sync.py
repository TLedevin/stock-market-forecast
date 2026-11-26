"""Sync the raw parquet files with Azure Blob Storage (the durable source of truth).

Credentials come from .env (see .env.example): AZURE_STORAGE_ACCOUNT, AZURE_STORAGE_SAS_TOKEN
and optionally AZURE_STORAGE_CONTAINER (default: etf-data).

Usage:
    uv run python -m src.storage.blob_sync push   # data/raw -> blob raw/
    uv run python -m src.storage.blob_sync pull   # blob raw/ -> data/raw
"""

import argparse
import os
from pathlib import Path

from azure.storage.blob import ContainerClient
from dotenv import load_dotenv

BLOB_PREFIX = "raw/"


def get_container() -> ContainerClient:
    load_dotenv()
    account = os.environ.get("AZURE_STORAGE_ACCOUNT")
    sas = os.environ.get("AZURE_STORAGE_SAS_TOKEN", "").lstrip("?")
    if not account or not sas:
        raise SystemExit("Set AZURE_STORAGE_ACCOUNT and AZURE_STORAGE_SAS_TOKEN in .env (see .env.example).")
    return ContainerClient(
        account_url=f"https://{account}.blob.core.windows.net",
        container_name=os.environ.get("AZURE_STORAGE_CONTAINER", "etf-data"),
        credential=sas,
    )


def push(container: ContainerClient, local_dir: Path) -> None:
    files = sorted(p for p in local_dir.rglob("*") if p.is_file())
    for path in files:
        blob_name = BLOB_PREFIX + path.relative_to(local_dir).as_posix()
        with open(path, "rb") as f:
            container.upload_blob(blob_name, f, overwrite=True)
        print(f"  up   {blob_name}")
    print(f"pushed {len(files)} files")


def pull(container: ContainerClient, local_dir: Path) -> None:
    n = 0
    for blob in container.list_blobs(name_starts_with=BLOB_PREFIX):
        target = local_dir / blob.name.removeprefix(BLOB_PREFIX)
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "wb") as f:
            container.download_blob(blob.name).readinto(f)
        print(f"  down {blob.name}")
        n += 1
    print(f"pulled {n} files")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("direction", choices=["push", "pull"])
    parser.add_argument("--local", default="data/raw", type=Path)
    args = parser.parse_args()

    container = get_container()
    if args.direction == "push":
        push(container, args.local)
    else:
        pull(container, args.local)


if __name__ == "__main__":
    main()
