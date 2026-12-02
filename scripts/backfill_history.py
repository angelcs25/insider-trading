"""Download Form 4 filings for a date range into data/raw (same layout as the S3 lake).

Fetches each ticker's filing history once instead of calling the daily Lambda for every
day. Files already on disk are skipped, so rerunning resumes where it stopped.

    python scripts/backfill_history.py --years 2
    python scripts/backfill_history.py --start 2025-01-01 --tickers AAPL,NVDA
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src" / "ingest"))

from edgar import (
    SUBMISSIONS_PAGE_URL,
    SUBMISSIONS_URL,
    TICKERS_URL,
    EdgarClient,
    Filing,
    build_ticker_map,
    insider_filings_between,
    older_pages_needed,
)

log = logging.getLogger("backfill")

SOURCE = "sec_form4"

# keep in sync with infrastructure/variables.tf
DEFAULT_WATCHLIST = [
    "AAPL",
    "MSFT",
    "NVDA",
    "AMZN",
    "GOOGL",
    "META",
    "TSLA",
    "AVGO",
    "JPM",
    "V",
    "NFLX",
    "AMD",
    "PLTR",
    "COIN",
    "CRM",
    "ORCL",
]


def raw_path(data_dir: Path, f: Filing) -> Path:
    return (
        data_dir
        / "raw"
        / f"source={SOURCE}"
        / f"filing_date={f.filing_date}"
        / f"ticker={f.ticker}"
        / f"{f.accession}.xml"
    )


def list_filings(client, ticker: str, cik: int, start: str, end: str) -> list[Filing]:
    submissions = client.get_json(SUBMISSIONS_URL.format(cik=cik))
    blocks = [submissions.get("filings", {}).get("recent", {})]
    for name in older_pages_needed(submissions, start):
        blocks.append(client.get_json(SUBMISSIONS_PAGE_URL.format(name=name)))

    seen: dict[str, Filing] = {}
    for block in blocks:
        for f in insider_filings_between(block, ticker, cik, start, end):
            seen.setdefault(f.accession, f)
    return sorted(seen.values(), key=lambda f: (f.filing_date, f.accession))


def write_atomic(path: Path, body: bytes) -> None:
    # temp file + rename so a crash can't leave a partial file that looks complete
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".part")
    tmp.write_bytes(body)
    tmp.replace(path)


def write_manifests(data_dir: Path, by_date: dict[str, list[str]], tickers: list[str]) -> None:
    # merge with any manifest the Lambda already wrote for that day
    for filing_date, keys in by_date.items():
        path = data_dir / "raw" / f"source={SOURCE}" / f"filing_date={filing_date}" / "_manifest.json"
        old = json.loads(path.read_text()) if path.exists() else {}
        all_keys = sorted(set(old.get("keys", [])) | set(keys))
        manifest = {
            "source": SOURCE,
            "filing_date": filing_date,
            "tickers_requested": sorted(set(old.get("tickers_requested", [])) | set(tickers)),
            "tickers_unknown": old.get("tickers_unknown", []),
            "files_written": len(all_keys),
            "keys": all_keys,
            "run_at": datetime.now(UTC).isoformat(),
            "written_by": "backfill_history",
        }
        write_atomic(path, json.dumps(manifest, indent=2).encode())


def run(client, tickers: list[str], start: str, end: str, data_dir: Path, s3=None, bucket: str | None = None) -> dict:
    ticker_map = build_ticker_map(client.get_json(TICKERS_URL))

    # find every filing in the window
    todo: list[Filing] = []
    unknown = []
    for ticker in tickers:
        cik = ticker_map.get(ticker)
        if cik is None:
            unknown.append(ticker)
            log.warning("unknown ticker %s (not in SEC company_tickers.json)", ticker)
            continue
        found = list_filings(client, ticker, cik, start, end)
        log.info("%-5s cik=%-8s %4d Form 4 filings in window", ticker, cik, len(found))
        todo.extend(found)

    pending = [f for f in todo if not raw_path(data_dir, f).exists()]
    est_min = len(pending) * client.min_interval_s / 60
    log.info(
        "discovered %d filings, %d already on disk, %d to download (~%.0f min at the SEC rate limit)",
        len(todo),
        len(todo) - len(pending),
        len(pending),
        est_min,
    )

    # download the ones not on disk yet
    by_date: dict[str, list[str]] = defaultdict(list)
    failed: list[dict] = []
    started = time.monotonic()
    for i, f in enumerate(todo, 1):
        path = raw_path(data_dir, f)
        key = path.relative_to(data_dir).as_posix()
        if not path.exists():
            try:
                body = client.get_bytes(f.xml_url)
            except Exception as err:
                failed.append({"accession": f.accession, "ticker": f.ticker, "url": f.xml_url, "error": str(err)})
                log.warning("failed %s %s: %s", f.ticker, f.accession, err)
                continue
            write_atomic(path, body)
            if s3 is not None:
                s3.put_object(
                    Bucket=bucket,
                    Key=key,
                    Body=body,
                    ContentType="application/xml",
                    Metadata={"form": f.form, "source-url": f.xml_url},
                )
        by_date[f.filing_date].append(key)

        if i % 100 == 0 or i == len(todo):
            rate = i / max(time.monotonic() - started, 1e-9)
            log.info("progress %d/%d (%.1f filings/s)", i, len(todo), rate)

    write_manifests(data_dir, by_date, tickers)
    if s3 is not None:
        for filing_date in by_date:
            key = f"raw/source={SOURCE}/filing_date={filing_date}/_manifest.json"
            s3.put_object(Bucket=bucket, Key=key, Body=(data_dir / key).read_bytes(), ContentType="application/json")

    report = {
        "start": start,
        "end": end,
        "tickers": tickers,
        "tickers_unknown": unknown,
        "filings_in_window": len(todo),
        "downloaded_now": len(pending) - len(failed),
        "failed": failed,
        "filing_dates": len(by_date),
        "finished_at": datetime.now(UTC).isoformat(),
    }
    write_atomic(data_dir / "raw" / f"source={SOURCE}" / "_backfill_report.json", json.dumps(report, indent=2).encode())
    return report


def parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--years", type=float, default=2, help="how far back from --end (default 2)")
    p.add_argument("--start", help="YYYY-MM-DD; overrides --years")
    p.add_argument(
        "--end", default=(date.today() - timedelta(days=1)).isoformat(), help="YYYY-MM-DD (default yesterday)"
    )
    p.add_argument("--tickers", help="comma separated; default = the watchlist")
    p.add_argument("--data-dir", default=str(ROOT / "data"))
    p.add_argument(
        "--user-agent", default=os.getenv("SEC_USER_AGENT"), help="'app-name you@email.com' (or env SEC_USER_AGENT)"
    )
    p.add_argument("--s3-bucket", help="also upload every new file to this bucket (needs boto3 + AWS creds)")
    args = p.parse_args(argv)

    end = date.fromisoformat(args.end)
    args.start = (
        date.fromisoformat(args.start).isoformat()
        if args.start
        else (end - timedelta(days=round(365 * args.years))).isoformat()
    )
    args.end = end.isoformat()
    if args.start > args.end:
        p.error("--start is after --end")
    if not args.user_agent:
        p.error(
            "SEC requires a User-Agent with your email: "
            "--user-agent 'insider-trading you@email.com' or set SEC_USER_AGENT"
        )
    raw = args.tickers.split(",") if args.tickers else DEFAULT_WATCHLIST
    args.tickers = list(dict.fromkeys(t.strip().upper() for t in raw if t.strip()))
    return args


def main(argv=None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)-5s | %(message)s", datefmt="%H:%M:%S")
    load_dotenv(ROOT / ".env")
    args = parse_args(argv)
    s3 = None
    if args.s3_bucket:
        import boto3

        s3 = boto3.client("s3")
    log.info("backfilling %s -> %s for %d tickers", args.start, args.end, len(args.tickers))
    report = run(
        EdgarClient(args.user_agent), args.tickers, args.start, args.end, Path(args.data_dir), s3, args.s3_bucket
    )
    log.info(
        "done: %d filings in window, %d downloaded now, %d failed",
        report["filings_in_window"],
        report["downloaded_now"],
        len(report["failed"]),
    )
    if report["failed"]:
        log.warning("re-run the same command to retry the failures (see _backfill_report.json)")


if __name__ == "__main__":
    main()
