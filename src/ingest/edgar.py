import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
SUBMISSIONS_PAGE_URL = "https://data.sec.gov/submissions/{name}"
ARCHIVE_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{accession_nodash}/{filename}"

INSIDER_FORMS = {"4", "4/A"}
RETRYABLE_STATUS = {403, 429, 500, 502, 503, 504}  # SEC returns 403 when throttling


@dataclass(frozen=True)
class Filing:
    ticker: str
    cik: int
    accession: str
    form: str
    filing_date: str
    xml_filename: str

    @property
    def xml_url(self) -> str:
        return ARCHIVE_URL.format(
            cik=self.cik,
            accession_nodash=self.accession.replace("-", ""),
            filename=self.xml_filename,
        )


class EdgarClient:
    def __init__(self, user_agent: str, min_interval_s: float = 0.2, max_retries: int = 4):
        if "@" not in user_agent:
            raise ValueError("SEC requires a User-Agent that includes a contact email")
        self.user_agent = user_agent
        self.min_interval_s = min_interval_s  # 0.2s = max 5 req/s, half the SEC limit
        self.max_retries = max_retries
        self._last_request = 0.0

    def _throttle(self) -> None:
        wait = self.min_interval_s - (time.monotonic() - self._last_request)
        if wait > 0:
            time.sleep(wait)
        self._last_request = time.monotonic()

    def get_bytes(self, url: str) -> bytes:
        for attempt in range(self.max_retries + 1):
            self._throttle()
            req = urllib.request.Request(url, headers={"User-Agent": self.user_agent})
            try:
                with urllib.request.urlopen(req, timeout=30) as resp:
                    return resp.read()
            except urllib.error.HTTPError as err:
                if err.code not in RETRYABLE_STATUS or attempt == self.max_retries:
                    raise
                time.sleep(2**attempt)  # exponential backoff: 1, 2, 4, 8 seconds
        raise RuntimeError("unreachable")

    def get_json(self, url: str) -> dict:
        return json.loads(self.get_bytes(url))


def build_ticker_map(company_tickers: dict) -> dict[str, int]:
    """company_tickers.json looks like {"0": {"cik_str": 320193, "ticker": "AAPL", ...}}."""
    return {row["ticker"].upper(): int(row["cik_str"]) for row in company_tickers.values()}


def insider_filings_between(block: dict, ticker: str, cik: int, start: str, end: str) -> list[Filing]:
    """Pick the Form 4 / 4/A filings with start <= filingDate <= end from one block.

    A "block" is column oriented: parallel lists where index i across every list
    describes one filing. It is either submissions["filings"]["recent"] or one of
    the older pages listed in submissions["filings"]["files"] (same shape).
    ISO dates ("2026-11-17") compare correctly as plain strings.
    """
    forms = block.get("form", [])
    out: list[Filing] = []
    for i, form in enumerate(forms):
        filed = block["filingDate"][i]
        if form not in INSIDER_FORMS or not (start <= filed <= end):
            continue
        primary = block["primaryDocument"][i]
        out.append(
            Filing(
                ticker=ticker,
                cik=cik,
                accession=block["accessionNumber"][i],
                form=form,
                filing_date=filed,
                # "xslF345X05/wk-form4.xml" is the rendered HTML view; the bare name is the raw XML
                xml_filename=primary.rsplit("/", 1)[-1],
            )
        )
    return out


def insider_filings_on(submissions: dict, ticker: str, cik: int, filing_date: str) -> list[Filing]:
    """Pick the Form 4 / 4/A filings from an issuer's submissions JSON for one date."""
    recent = submissions.get("filings", {}).get("recent", {})
    return insider_filings_between(recent, ticker, cik, filing_date, filing_date)


def older_pages_needed(submissions: dict, start: str) -> list[str]:
    """Names of the older submission pages that could hold filings on or after `start`.

    `recent` only holds ~1 year / ~1,000 filings. Busy issuers (AMZN, META, PLTR file
    hundreds of Form 4s a year) push older filings into pages like
    "CIK0001018724-submissions-001.json", each with a filingFrom/filingTo range.
    We only fetch pages whose range overlaps the backfill window.
    """
    files = submissions.get("filings", {}).get("files", [])
    return [f["name"] for f in files if f.get("filingTo", "") >= start]
