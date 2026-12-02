"""Parse every raw Form 4 XML into one table: data/curated/trades.parquet

python scripts/build_trades.py
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src" / "transform"))

from form4 import CODES, FIELDS, parse_form4

log = logging.getLogger("build_trades")

# tests fail if this drifts from form4.FIELDS
SCHEMA = pa.schema(
    [
        ("trade_id", pa.string()),  # <accession>-n1, -d1, ...
        ("filing_date", pa.date32()),
        ("accession", pa.string()),
        ("form", pa.string()),
        ("ticker", pa.string()),  # from the folder name
        ("issuer_ticker", pa.string()),  # as written in the XML
        ("issuer_name", pa.string()),
        ("insider", pa.string()),
        ("insider_cik", pa.string()),
        ("all_insiders", pa.string()),
        ("role", pa.string()),
        ("is_director", pa.bool_()),
        ("is_officer", pa.bool_()),
        ("is_ten_percent_owner", pa.bool_()),
        ("tx_table", pa.string()),
        ("security", pa.string()),
        ("transaction_date", pa.date32()),
        ("code", pa.string()),
        ("code_label", pa.string()),
        ("direction", pa.string()),
        ("shares", pa.float64()),
        ("price", pa.float64()),
        ("value", pa.float64()),
        ("shares_owned_after", pa.float64()),
        ("ownership", pa.string()),
        ("planned_10b5_1", pa.bool_()),
        ("price_note", pa.string()),
        ("source_file", pa.string()),
        ("built_at", pa.timestamp("us", tz="UTC")),
    ]
)


def _partition_value(path: Path, name: str) -> str | None:
    """'ticker=AAPL' -> 'AAPL'"""
    for part in path.parts:
        if part.startswith(f"{name}="):
            return part.split("=", 1)[1]
    return None


def _to_date(text: str | None):
    if not text:
        return None
    try:
        return datetime.strptime(text[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def rows_from_file(path: Path, raw_root: Path, built_at: datetime) -> list[dict]:
    accession = path.stem
    filing_date = _partition_value(path, "filing_date")
    watch_ticker = _partition_value(path, "ticker")
    rows = []
    counters = Counter()
    for t in parse_form4(path.read_bytes(), accession=accession, filing_date=filing_date):
        # stable id: same filing -> same ids on every rebuild
        prefix = "n" if t["table"] == "non-derivative" else "d"
        counters[prefix] += 1
        rows.append(
            {
                **t,
                "trade_id": f"{accession}-{prefix}{counters[prefix]}",
                "filing_date": _to_date(filing_date),
                "ticker": watch_ticker or t["ticker"],
                "issuer_ticker": t["ticker"],
                "tx_table": t["table"],
                "transaction_date": _to_date(t["date"]),
                "source_file": path.relative_to(raw_root).as_posix(),
                "built_at": built_at,
            }
        )
    return rows


def quality_report(rows: list[dict], files: int, bad_files: list[dict]) -> dict:
    n = len(rows) or 1
    ids = Counter(r["trade_id"] for r in rows)
    return {
        "files_read": files,
        "files_unparseable": bad_files,
        "rows": len(rows),
        "duplicate_trade_ids": [k for k, v in ids.items() if v > 1][:20],
        "pct_missing_price": round(100 * sum(r["price"] is None for r in rows) / n, 2),
        "pct_missing_date": round(100 * sum(r["transaction_date"] is None for r in rows) / n, 2),
        "unknown_codes": sorted({r["code"] for r in rows if r["code"] not in CODES}, key=str),
        "ticker_mismatch": sum(1 for r in rows if r["issuer_ticker"] and r["issuer_ticker"] != r["ticker"]),
        "rows_by_code": dict(Counter(r["code"] for r in rows).most_common()),
        "min_filing_date": str(min((r["filing_date"] for r in rows if r["filing_date"]), default="")),
        "max_filing_date": str(max((r["filing_date"] for r in rows if r["filing_date"]), default="")),
    }


def build(data_dir: Path) -> tuple[Path, dict]:
    raw_root = data_dir / "raw"
    files = sorted(raw_root.glob("source=sec_form4/filing_date=*/ticker=*/*.xml"))
    if not files:
        raise SystemExit(f"no Form 4 XMLs under {raw_root} - run scripts/backfill_history.py first")

    built_at = datetime.now(UTC)
    rows: list[dict] = []
    seen_accessions: set[str] = set()
    bad: list[dict] = []
    for path in files:
        # same filing under two tickers -> count it once
        if path.stem in seen_accessions:
            continue
        seen_accessions.add(path.stem)
        try:
            rows.extend(rows_from_file(path, raw_root, built_at))
        except Exception as err:
            bad.append({"file": path.relative_to(raw_root).as_posix(), "error": str(err)[:200]})

    report = quality_report(rows, len(files), bad)
    if not rows:
        raise SystemExit("parsed 0 trades - refusing to write an empty table")
    if report["duplicate_trade_ids"]:
        raise SystemExit(f"duplicate trade_ids: {report['duplicate_trade_ids']}")

    out_dir = data_dir / "curated"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / "trades.parquet"
    table = pa.Table.from_pylist([{k: r.get(k) for k in SCHEMA.names} for r in rows], schema=SCHEMA)
    pq.write_table(table, out, compression="zstd")
    (out_dir / "trades_quality.json").write_text(json.dumps(report, indent=2, default=str))
    return out, report


def main(argv=None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)-5s | %(message)s", datefmt="%H:%M:%S")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--data-dir", default=str(ROOT / "data"))
    args = p.parse_args(argv)
    out, report = build(Path(args.data_dir))
    log.info(
        "wrote %s: %d trades from %d files (%s -> %s)",
        out,
        report["rows"],
        report["files_read"],
        report["min_filing_date"],
        report["max_filing_date"],
    )
    log.info(
        "missing price %.1f%%, unparseable files %d, codes %s",
        report["pct_missing_price"],
        len(report["files_unparseable"]),
        report["rows_by_code"],
    )


__all__ = ["SCHEMA", "FIELDS", "build"]

if __name__ == "__main__":
    main()
