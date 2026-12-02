# insider-trading
Serverless pipeline that collects SEC Form 4 insider-trading filings every day for a watchlist of public companies, lands them in an S3 data lake, and models them in **BigQuery** for a **Power BI** report.

```
SEC EDGAR ──Lambda (daily)──► S3 raw XML ──► Parquet ──► BigQuery star schema ──► Power BI
          └─backfill_history.py (2 years)─┘
```

| Part | What | Where |
|---|---|---|
| 1 | Daily ingest: Lambda + EventBridge + S3, Terraform, GitHub OIDC deploys | `src/ingest`, `infrastructure/`, `bootstrap/` |
| 2 | Form 4 XML parser | `src/transform/form4.py` |
| 3 | 2-year backfill, Parquet build, BigQuery load + SQL models, Power BI | `scripts/`, `sql/`, `infrastructure/gcp`, `powerbi/` |

**Walkthrough of Part 3:** [docs/warehouse_and_powerbi.md](docs/warehouse_and_powerbi.md)

## Quick start (Windows PowerShell)

```powershell
python -m venv .venv; .\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
pytest -q

copy .env.example .env                           # then put your own email + GCP project in .env
python scripts/backfill_history.py --years 2     # SEC -> data/raw  (resumable)
python scripts/build_trades.py                   # data/raw -> data/curated/trades.parquet
python scripts/load_bigquery.py                  # -> BigQuery dataset insider_trading
```

Then open Power BI Desktop → Get data → Google BigQuery → `insider_trading` (details in the walkthrough).
