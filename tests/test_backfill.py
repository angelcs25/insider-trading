import json

import backfill_history as bf

RECENT = {
    "accessionNumber": ["A-1", "A-2", "A-3"],
    "filingDate": ["2026-11-20", "2026-01-05", "2026-11-20"],
    "form": ["4", "4", "8-K"],
    "primaryDocument": ["xsl/a1.xml", "xsl/a2.xml", "x.htm"],
}
OLD_PAGE = {
    "accessionNumber": ["B-1", "B-2"],
    "filingDate": ["2025-06-01", "2023-01-01"],
    "form": ["4/A", "4"],
    "primaryDocument": ["xsl/b1.xml", "xsl/b2.xml"],
}


class FakeEdgar:
    min_interval_s = 0

    def __init__(self, fail_on=()):
        self.urls = []
        self.fail_on = fail_on

    def get_json(self, url):
        self.urls.append(url)
        if url.endswith("company_tickers.json"):
            return {"0": {"cik_str": 1, "ticker": "AAPL"}}
        if url.endswith("-submissions-001.json"):
            return OLD_PAGE
        return {
            "filings": {
                "recent": RECENT,
                "files": [
                    {
                        "name": "CIK0000000001-submissions-001.json",
                        "filingFrom": "2020-01-01",
                        "filingTo": "2025-12-31",
                    },
                    {
                        "name": "CIK0000000001-submissions-002.json",
                        "filingFrom": "2010-01-01",
                        "filingTo": "2019-12-31",
                    },
                ],
            }
        }

    def get_bytes(self, url):
        self.urls.append(url)
        if any(x in url for x in self.fail_on):
            raise RuntimeError("SEC said no")
        return b"<ownershipDocument/>"


def test_backfill_reads_older_pages_and_respects_window(tmp_path):
    client = FakeEdgar()
    report = bf.run(client, ["AAPL"], "2024-12-01", "2026-11-28", tmp_path)
    xmls = sorted(p.name for p in tmp_path.rglob("*.xml"))
    assert xmls == ["A-1.xml", "A-2.xml", "B-1.xml"]  # B-2 (2023) is outside the window
    assert not any("submissions-002" in u for u in client.urls)  # 2010-2019 page never fetched
    assert report["filings_in_window"] == 3


def test_backfill_is_resumable(tmp_path):
    bf.run(FakeEdgar(), ["AAPL"], "2024-12-01", "2026-11-28", tmp_path)
    again = FakeEdgar()
    report = bf.run(again, ["AAPL"], "2024-12-01", "2026-11-28", tmp_path)
    assert report["downloaded_now"] == 0
    assert not any(u.endswith(".xml") for u in again.urls)


def test_one_failed_filing_does_not_stop_the_run(tmp_path):
    report = bf.run(FakeEdgar(fail_on=("b1",)), ["AAPL", "NOPE"], "2024-12-01", "2026-11-28", tmp_path)
    assert [f["accession"] for f in report["failed"]] == ["B-1"]
    assert report["tickers_unknown"] == ["NOPE"]
    assert len(list(tmp_path.rglob("*.xml"))) == 2


def test_manifest_merges_with_existing_lambda_manifest(tmp_path):
    day = tmp_path / "raw/source=sec_form4/filing_date=2026-11-20"
    day.mkdir(parents=True)
    (day / "_manifest.json").write_text(json.dumps({"keys": ["raw/x/from-lambda.xml"], "tickers_requested": ["MSFT"]}))
    bf.run(FakeEdgar(), ["AAPL"], "2026-11-20", "2026-11-20", tmp_path)
    manifest = json.loads((day / "_manifest.json").read_text())
    assert "raw/x/from-lambda.xml" in manifest["keys"]
    assert "raw/source=sec_form4/filing_date=2026-11-20/ticker=AAPL/A-1.xml" in manifest["keys"]
    assert manifest["tickers_requested"] == ["AAPL", "MSFT"]


def test_args_default_to_two_years_and_require_user_agent(monkeypatch):
    monkeypatch.delenv("SEC_USER_AGENT", raising=False)
    args = bf.parse_args(["--end", "2026-11-28", "--user-agent", "x me@mail.com", "--tickers", "aapl, msft,aapl"])
    assert (args.start, args.end) == ("2024-11-28", "2026-11-28")
    assert args.tickers == ["AAPL", "MSFT"]
