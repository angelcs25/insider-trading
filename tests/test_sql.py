import load_bigquery as lb
import pytest


def test_sql_files_render_in_dependency_order():
    names = [n for n, _ in lb.render_sql("proj.ds")]
    assert names[0] == "01_stg_trades.sql"
    assert names == sorted(names)
    # every object the post-load check expects is created by some file
    created = " ".join(sql for _, sql in lb.render_sql("proj.ds"))
    for obj in lb.EXPECTED_OBJECTS:
        assert f"`proj.ds.{obj}`" in created


def test_no_placeholder_left_behind():
    for name, sql in lb.render_sql("proj.ds"):
        assert "{{" not in sql, name


def test_sql_is_valid_bigquery():
    sqlglot = pytest.importorskip("sqlglot")
    for _, sql in lb.render_sql("proj.ds"):
        sqlglot.parse_one(sql, read="bigquery")  # raises ParseError on a syntax error


def test_models_run_end_to_end_on_fixture_data(tmp_path):
    """Runs the BigQuery SQL in DuckDB (translated by sqlglot) against a real Parquet build."""
    sqlglot = pytest.importorskip("sqlglot")
    duckdb = pytest.importorskip("duckdb")
    import re
    import shutil
    from pathlib import Path

    import build_trades as bt

    fx = Path(__file__).parent / "fixtures"
    dest = tmp_path / "raw/source=sec_form4/filing_date=2026-10-16/ticker=AAPL"
    dest.mkdir(parents=True)
    shutil.copy(fx / "form4_sample.xml", dest / "0000320193-26-000101.xml")
    shutil.copy(fx / "form4_joint_with_options.xml", dest / "0000000000-26-000002.xml")
    out, report = bt.build(tmp_path)

    con = duckdb.connect()
    con.execute(f"CREATE SCHEMA ds; CREATE TABLE ds.raw_trades AS SELECT * FROM '{out.as_posix()}'")
    for _, sql in lb.render_sql("ds"):
        duck = sqlglot.transpile(sql, read="bigquery", write="duckdb")[0]
        duck = re.sub(r"PARTITION BY DATE_TRUNC\(.*?\)\)?\s*CLUSTER BY \w+, \w+", "", duck, flags=re.S)
        con.execute(duck)
    assert con.execute("SELECT COUNT(*) FROM ds.fct_insider_trades").fetchone()[0] == report["rows"]
    dups = con.execute("SELECT COUNT(*) - COUNT(DISTINCT trade_id) FROM ds.fct_insider_trades").fetchone()[0]
    assert dups == 0
