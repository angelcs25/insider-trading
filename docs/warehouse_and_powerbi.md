# Part 3: Two years of history → BigQuery → Power BI

Every morning a Lambda asks the SEC which Form 4s were filed yesterday and drops the raw XML into S3.
This part turns those files into something people can query and look at:

```mermaid
flowchart LR
    SEC[(SEC EDGAR)] -- daily Lambda --> S3[(S3 raw lake<br/>XML per filing)]
    SEC -- backfill_history.py<br/>2 years, once --> RAW
    S3 -- aws s3 sync --> RAW[data/raw<br/>same partitions]
    RAW -- build_trades.py<br/>parse + checks --> PQ[trades.parquet]
    PQ -- load_bigquery.py<br/>load job --> BQRAW[(BigQuery<br/>raw_trades)]
    BQRAW -- sql/01..07 --> MODEL[(stg → dims → fact → marts)]
    MODEL -- Import --> PBI[Power BI report]
```

**Why two clouds?** AWS handles collection (cheap, scheduled, serverless) and Google Cloud handles
analytics. I picked BigQuery because it's a serverless warehouse with a generous free tier and a native
Power BI connector. The Parquet file is the hand-off between them.

---

## Step 1: Backfill two years (`scripts/backfill_history.py`)

The Lambda answers what was filed on one specific date. Getting two years of history that way would
require 500+ daily invocations, with each run re-downloading filing histories for all 16 tracked tickers.
That would result in thousands of unnecessary API requests against a service limited to 10 requests per second.

To efficiently build the historical dataset, I created a dedicated backfill script that:

1. Downloads each ticker's filing history once (`data.sec.gov/submissions/CIK….json`).
2. Uses the `recent` block for newer filings and only fetches additional pages listed under `filings.files`
   when they overlap the requested date window. Busy issuers such as AMZN, META, and PLTR often need these
   extra pages because their filing history exceeds the JSON's default coverage.
3. Extracts all Form 4 and 4/A filings in the window using `insider_filings_between()`, a generalized
   version of the existing `insider_filings_on()` function.
4. Downloads the XML filings at 5 requests per second through the existing `EdgarClient`, reusing its
   throttling and retry logic.

It writes to the same folder layout as the S3 lake, so history and daily data look identical downstream.
I also made it safe to interrupt and rerun:

- **Resumable:** files already on disk are skipped. My first run found 3,358 filings and skipped the 52 the Lambda had already collected.
- **Atomic writes:** each file is written as `.part` and renamed when complete, so a crash never leaves a half-written XML.
- **Failures don't stop the run:** a bad filing is logged to `_backfill_report.json` and retried on the next run.
- **Manifests are merged, not overwritten,** so the backfill and the daily Lambda never erase each other's work.

## Step 2: Flatten to Parquet (`scripts/build_trades.py`)

BigQuery reads tables, not Form 4 XML. This step runs the Part 2 parser over every filing and writes one
row per transaction to `data/curated/trades.parquet`.

- Every row gets a stable `trade_id` (`<accession>-n1`, `-d1`, …), so rebuilding always produces the same IDs and reloads never create duplicates.
- The Parquet file carries real types (dates, numbers, booleans), so BigQuery doesn't have to guess.
- The build stops if it finds zero rows or duplicate IDs, and writes a quality report (missing prices, unknown codes, unparseable files).

Real data forced two parser fixes. Job titles are free text, and some issuers (PLTR) only write
"See Remarks", so the parser now reads the real title from the filing's remarks. I also key insiders on
their SEC ID (CIK), because names are spelled differently from filing to filing.

## Step 3: Model it in BigQuery (`scripts/load_bigquery.py`, `sql/`)

The loader creates the `insider_trading` dataset, loads the Parquet into `raw_trades`, builds the models in
order, and runs checks.

**I reload the whole table on every run** instead of appending. It's idempotent (no duplicates, ever), it takes
seconds at this size, and it works in the free BigQuery sandbox, which doesn't allow `MERGE`. Tables are
**partitioned by month** and **clustered by ticker and code**, so a query for one company or one month reads a
fraction of the data. Every query runs with a 1 GB cap so a mistake can't turn into a bill.

The SQL builds a star schema:

| Model | What it is |
|---|---|
| `stg_trades` (view) | Cleans and enriches raw rows: role groups, open-market flag, net dollar flow, days to file |
| `dim_company`, `dim_insider`, `dim_date` | One row per company, per insider (by CIK), per calendar day |
| `fct_insider_trades` | One row per transaction, keyed to the three dimensions |
| `mart_monthly_flow` | Buys, sells and net flow per company per month, plus how much selling was under 10b5-1 plans |
| `mart_cluster_events` | 3+ different insiders trading the same direction within 14 days |

The most important rule lives in staging: **only open-market purchases (P) and sales (S) of actual shares count
as buying or selling.** Grants, tax withholding and option exercises are compensation mechanics, and counting
them would make every company look like it's under heavy insider selling.

After the build, the loader checks inside BigQuery that the row count matches the Parquet file, no `trade_id`
repeats, and every trade points at an existing company, insider and date.

```powershell
gcloud auth application-default login     # one time
python scripts/load_bigquery.py           # reads GCP_PROJECT from .env
```

The GCP side can also be created with Terraform (`infrastructure/gcp/`): the dataset plus a read-only service
account for Power BI.

## Step 4: Power BI

Power BI connects to BigQuery with the built-in connector in **Import** mode. The data is small and changes at
most daily, so Import is faster for users and doesn't query BigQuery on every click.

The model is the star from BigQuery: `dim_company`, `dim_insider` and `dim_date` filter `fct_insider_trades`
one-to-many, with single-direction filtering. `dim_date` is marked as the date table, and its link to
`filing_date` is inactive, used only by the measure that counts filings by the day they became public.

The measures are in `powerbi/measures.dax`, including:

- `Open-Market Buys $`, `Open-Market Sells $`, `Net Insider Flow $`
- `Discretionary Sells $` and `% Sells Under 10b5-1` (planned sales say little; discretionary ones are the signal)
- Time intelligence: `Net Flow YTD`, `Net Flow Prior Year`, `Net Flow 90d Rolling`

The report has four pages:

1. **Overview:** sells and buys, planned vs. unplanned selling by company, and monthly selling
2. **Company deep dive:** rolling net flow, top insiders and every trade; reached by drill-through from the overview
3. **Insider buying:** the 58 open-market purchases, by company and insider
4. **Signals:** cluster sells, companies with the most unplanned selling, and late filers

Screenshots and the findings are in the [README](../README.md).

## Testing

27 tests run with `python -m pytest -q`. They cover the backfill (date window, resume, failures, manifest
merging), the Parquet build (stable IDs, no double counting) and the SQL. Since BigQuery doesn't run locally,
the SQL test translates the models to DuckDB with sqlglot and runs all seven against real filings, checking row
counts and keys.

## Run it

```powershell
copy .env.example .env                    # add your email and GCP project
pip install -r requirements-dev.txt
python scripts/backfill_history.py        # ~15-30 min, rerun to resume
python scripts/build_trades.py
python scripts/load_bigquery.py
```

Then open Power BI Desktop → Get data → Google BigQuery → `insider_trading`.

## What's next

- Orchestrate the daily S3 → BigQuery step with Airflow
- Add daily stock prices to measure returns after cluster sells and large unplanned sales (this watchlist had no cluster buys)
- Switch to incremental loads once the data grows
