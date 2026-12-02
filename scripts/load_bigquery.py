"""Load data/curated/trades.parquet into BigQuery and build the warehouse models.

    gcloud auth application-default login          # once: lets Python use your Google login
    python scripts/load_bigquery.py --project YOUR_GCP_PROJECT_ID
    python scripts/load_bigquery.py --project YOUR_GCP_PROJECT_ID --dry-run   # print SQL, touch nothing

What happens, in order:
  1. CREATE the dataset if it doesn't exist (dataset = BigQuery's word for a schema)
  2. LOAD   the Parquet into insider_trading.raw_trades, REPLACING its contents
  3. BUILD  every sql/NN_*.sql file in order: staging view -> dimensions -> fact -> marts
  4. CHECK  row counts and keys so a bad load fails loudly instead of quietly in Power BI

Why replace the whole table every run (WRITE_TRUNCATE) instead of appending/merging?
  - It's idempotent: run it 1 time or 10 times, same result. No duplicate rows ever.
  - 2 years x 16 tickers is tens of thousands of rows (a few MB); reloading it all takes seconds.
  - It works in the free BigQuery sandbox, which does NOT allow INSERT/UPDATE/MERGE (DML).
    Load jobs and CREATE TABLE ... AS SELECT are allowed, so the whole pipeline uses only those.
  At millions of rows a day you'd switch to loading only new partitions; not needed here.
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

# Safety net: refuse any single query that would scan more than this. Our models read
# megabytes; a mistake (e.g. accidental cross join) can't turn into a surprise bill.
MAX_BYTES_BILLED = 1 * 1024**3  # 1 GB (the free tier is 1 TB of scanning per month)

# The tables/views the models create, with the minimum rows we expect after a real backfill.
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
    """Read sql/NN_name.sql in order and fill in the dataset. The NN prefix IS the
    dependency order (staging before dims before facts), so no extra tooling is needed."""
    files = sorted(SQL_DIR.glob("[0-9][0-9]_*.sql"))
    if not files:
        raise SystemExit(f"no SQL files in {SQL_DIR}")
    return [(f.name, f.read_text().replace("{{ds}}", dataset_ref)) for f in files]


def load(client, bigquery, parquet: Path, table_id: str) -> int:
    job_config = bigquery.LoadJobConfig(
        source_format=bigquery.SourceFormat.PARQUET,
        write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE,
        # Month partitions: ~24 partitions for 2 years. Daily partitions would create
        # hundreds of tiny ones, which BigQuery handles worse, not better.
        time_partitioning=bigquery.TimePartitioning(type_=bigquery.TimePartitioningType.MONTH, field="filing_date"),
        clustering_fields=["ticker", "code"],
    )
    with parquet.open("rb") as fh:
        job = client.load_table_from_file(fh, table_id, job_config=job_config)
    job.result()  # waits; raises with BigQuery's error message if the load failed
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
    """Assertions that run IN BigQuery after every load. A failure stops the run."""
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
    # Read SEC_USER_AGENT / GCP_PROJECT from a local .env (gitignored) so personal
    # values never live in the code. Real environment variables still win.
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
    from google.cloud import bigquery  # imported here so --dry-run and tests don't need it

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
