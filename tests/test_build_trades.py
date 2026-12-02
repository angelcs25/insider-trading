import shutil
from pathlib import Path

import build_trades as bt
import pyarrow.parquet as pq
from form4 import FIELDS

FIXTURES = Path(__file__).parent / "fixtures"
RENAMED = {"table": "tx_table", "date": "transaction_date"}


def _lake(tmp_path, files):
    for (day, ticker, name), src in files.items():
        dest = tmp_path / "raw/source=sec_form4" / f"filing_date={day}" / f"ticker={ticker}" / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(FIXTURES / src, dest)
    return tmp_path


def test_schema_covers_every_parser_field():
    # If someone adds a field to form4.py and forgets the Parquet schema, this fails.
    missing = [f for f in FIELDS if RENAMED.get(f, f) not in bt.SCHEMA.names]
    assert missing == []


def test_build_writes_typed_parquet_with_stable_ids(tmp_path):
    lake = _lake(
        tmp_path,
        {
            ("2026-10-16", "AAPL", "0000320193-26-000101.xml"): "form4_sample.xml",
            ("2026-10-17", "AAPL", "0000000000-26-000002.xml"): "form4_joint_with_options.xml",
        },
    )
    out, report = bt.build(lake)
    table = pq.read_table(out)
    assert table.num_rows == report["rows"] > 0
    assert str(table.schema.field("transaction_date").type) == "date32[day]"
    ids_first = table.column("trade_id").to_pylist()

    _, _ = bt.build(lake)  # rebuild -> identical ids (needed for idempotent loads)
    assert pq.read_table(out).column("trade_id").to_pylist() == ids_first
    assert len(set(ids_first)) == len(ids_first)
    assert report["duplicate_trade_ids"] == []


def test_same_filing_under_two_tickers_is_counted_once(tmp_path):
    lake = _lake(
        tmp_path,
        {
            ("2026-10-16", "AAPL", "0000320193-26-000101.xml"): "form4_sample.xml",
            ("2026-10-16", "MSFT", "0000320193-26-000101.xml"): "form4_sample.xml",
        },
    )
    _, report = bt.build(lake)
    single, _ = bt.build(
        _lake(tmp_path / "one", {("2026-10-16", "AAPL", "0000320193-26-000101.xml"): "form4_sample.xml"})
    )
    assert report["rows"] == pq.read_table(single).num_rows


def test_watchlist_ticker_comes_from_the_folder(tmp_path):
    lake = _lake(tmp_path, {("2026-10-16", "AAPL", "0000320193-26-000101.xml"): "form4_sample.xml"})
    out, _ = bt.build(lake)
    assert set(pq.read_table(out).column("ticker").to_pylist()) == {"AAPL"}


def test_see_remarks_title_is_read_from_the_remarks():
    xml = (FIXTURES / "form4_sample.xml").read_text()
    xml = xml.replace("<officerTitle>Chief Example Officer</officerTitle>", "<officerTitle>See Remarks</officerTitle>")
    xml = xml.replace(
        "</ownershipDocument>",
        "<remarks>Officer title: Chief Executive Officer. Compiled ...</remarks></ownershipDocument>",
    )
    from form4 import parse_form4

    rows = parse_form4(xml.encode())
    assert rows
    assert rows[0]["role"].startswith("Chief Executive Officer")
