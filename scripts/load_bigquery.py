"""Load trades.parquet into BigQuery, build the sql/ models in order, then run checks.

    gcloud auth application-default login
    python scripts/load_bigquery.py             # project from GCP_PROJECT in .env
    python scripts/load_bigquery.py --dry-run   # print the SQL only

The table is fully replaced on every run (WRITE_TRUNCATE): no duplicates, and it works
in the BigQuery sandbox, which doesn't allow MERGE.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
SQL_DIR = ROOT / "sql"

log = logging.getLogger("load_bigquery")

MAX_BYTES_BILLED = 1 * 1024**3  # cost cap per query

EXPECTED_OBJECTS = [
    "stg_trades",
    "dim_company",
    "dim_insider",
    "dim_date",
    "fct_insider_trades",
    "mart_monthly_flow",
    "mart_cluster_events",
]


def render_sql(dataset_ref: str) -> list[tuple[str, str]]:
    # file number = build order
    files = sorted(SQL_DIR.glob("[0-9][0-9]_*.sql"))
    if not files:
        raise SystemExit(f"no SQL files in {SQL_DIR}")
    return [(f.name, f.read_text().replace("{{ds}}", dataset_ref)) for f in files]


def load(client, bigquery, parquet: Path, table_id: str) -> int:
    job_config = bigquery.LoadJobConfig(
        source_format=bigquery.SourceFormat.PARQUET,
        write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE,
        time_partitioning=bigquery.TimePartitioning(type_=bigquery.TimePartitioningType.MONTH, field="filing_date"),
        clustering_fields=["ticker", "code"],
    )
    with parquet.open("rb") as fh:
        job = client.load_table_from_file(fh, table_id, job_config=job_config)
    job.result()
    rows = client.get_table(table_id).num_rows
    log.info("loaded %s rows into %s (job %s)", f"{rows:,}", table_id, job.job_id)
    return rows


def build_models(client, bigquery, statements: list[tuple[str, str]]) -> None:
    cfg = bigquery.QueryJobConfig(maximum_bytes_billed=MAX_BYTES_BILLED)
    for name, sql in statements:
        job = client.query(sql, job_config=cfg)
        job.result()
        log.info("built %-28s (%s scanned)", name, _mb(job.total_bytes_processed))


def check(client, dataset_ref: str, expected_rows: int) -> None:
    # row count, duplicate ids, orphan keys
    q = f"""
    SELECT
      (SELECT COUNT(*) FROM `{dataset_ref}.raw_trades`) AS raw_rows,
      (SELECT COUNT(*) - COUNT(DISTINCT trade_id) FROM `{dataset_ref}.fct_insider_trades`) AS dup_trade_ids,
      (SELECT COUNT(*) FROM `{dataset_ref}.fct_insider_trades` f
         LEFT JOIN `{dataset_ref}.dim_insider` i USING (insider_key) WHERE i.insider_key IS NULL) AS orphan_insiders,
      (SELECT COUNT(*) FROM `{dataset_ref}.fct_insider_trades` f
         LEFT JOIN `{dataset_ref}.dim_company` c USING (ticker) WHERE c.ticker IS NULL) AS orphan_companies,
      (SELECT COUNT(*) FROM `{dataset_ref}.fct_insider_trades` f
         LEFT JOIN `{dataset_ref}.dim_date` d ON d.date = f.transaction_date WHERE d.date IS NULL) AS orphan_dates
    """
    r = dict(next(iter(client.query(q).result())).items())
    log.info("checks: %s", r)
    problems = []
    if r["raw_rows"] != expected_rows:
        problems.append(f"raw_trades has {r['raw_rows']} rows, parquet had {expected_rows}")
    for key in ("dup_trade_ids", "orphan_insiders", "orphan_companies", "orphan_dates"):
        if r[key]:
            problems.append(f"{key} = {r[key]}")
    if problems:
        raise SystemExit("data checks FAILED: " + "; ".join(problems))

    counts = client.query(
        " UNION ALL ".join(f"SELECT '{t}' AS t, COUNT(*) AS n FROM `{dataset_ref}.{t}`" for t in EXPECTED_OBJECTS)
    ).result()
    for row in counts:
        log.info("  %-22s %8s rows", row["t"], f"{row['n']:,}")


def _mb(n) -> str:
    return f"{(n or 0) / 1024**2:.2f} MB"


def main(argv=None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)-5s | %(message)s", datefmt="%H:%M:%S")
    load_dotenv(ROOT / ".env")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--project", default=os.getenv("GCP_PROJECT") or os.getenv("GOOGLE_CLOUD_PROJECT"))
    p.add_argument("--dataset", default=os.getenv("BQ_DATASET", "insider_trading"))
    p.add_argument("--location", default=os.getenv("BQ_LOCATION", "US"))
    p.add_argument("--parquet", default=str(ROOT / "data" / "curated" / "trades.parquet"))
    p.add_argument("--dry-run", action="store_true", help="print the SQL that would run and exit")
    args = p.parse_args(argv)
    if not args.project:
        p.error("pass --project YOUR_GCP_PROJECT_ID (or set GCP_PROJECT)")

    dataset_ref = f"{args.project}.{args.dataset}"
    statements = render_sql(dataset_ref)
    if args.dry_run:
        for name, sql in statements:
            print(f"-- ===== {name}\n{sql}\n")
        return

    parquet = Path(args.parquet)
    if not parquet.exists():
        raise SystemExit(f"{parquet} not found - run scripts/build_trades.py first")

    import pyarrow.parquet as pq
    from google.cloud import bigquery

    expected_rows = pq.ParquetFile(parquet).metadata.num_rows
    client = bigquery.Client(project=args.project, location=args.location)

    ds = bigquery.Dataset(dataset_ref)
    ds.location = args.location
    ds.description = "SEC Form 4 insider trades (github: insider-trading). Built by scripts/load_bigquery.py"
    ds.labels = {"project": "insider-trading", "managed-by": "python"}
    client.create_dataset(ds, exists_ok=True)
    log.info("dataset %s ready (%s)", dataset_ref, args.location)

    load(client, bigquery, parquet, f"{dataset_ref}.raw_trades")
    build_models(client, bigquery, statements)
    check(client, dataset_ref, expected_rows)
    log.info("done. In Power BI: Get Data > Google BigQuery > %s > %s", args.project, args.dataset)


if __name__ == "__main__":
    sys.exit(main())
