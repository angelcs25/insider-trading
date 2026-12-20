# Insider Trading Analysis: Two Years of SEC Form 4 Filings

[![CI](https://github.com/angelcs25/insider-trading/actions/workflows/ci.yml/badge.svg)](https://github.com/angelcs25/insider-trading/actions/workflows/ci.yml)

What do executives and directors at 16 of the largest US companies do with their own stock, and which of their
trades actually mean something? This project collects every Form 4 insider filing for those companies, models
them in BigQuery and analyzes them in Power BI.

**Scope:** 3,346 filings · 14,778 transactions · 286 insiders · 16 companies (AAPL, AMD, AMZN, AVGO, COIN, CRM,
GOOGL, JPM, META, MSFT, NFLX, NVDA, ORCL, PLTR, TSLA, V) · filed Dec 2, 2024 – Nov 30, 2026

---

## Key findings

1. **Insiders almost only sell.** They sold **$25.3B** of stock on the open market and bought **$1.2B**:
   7,688 sales against 58 purchases. $1.0B of the buying is one person (Elon Musk buying TSLA).

2. **81% of the selling was planned months in advance.** $20.4B was sold under 10b5-1 trading plans, which
   insiders set up ahead of time and can't time to news. The remaining **$4.9B of unplanned sales** are the
   trades that reflect a decision, and they're what this analysis focuses on.

3. **A few founders drive the totals.** The top 5 sellers account for **52%** of all sell dollars, and Jeff
   Bezos alone for **24% ($6.0B)**. The median sale was **$542K**. Dollar totals describe a handful of people,
   so the report shows seller counts and medians next to every total.

4. **Unplanned selling is concentrated in three companies.** NVDA ($2.3B), PLTR ($705M) and AVGO ($601M) make
   up **75%** of all unplanned selling. At AMZN and JPM, every sale went through a plan.

5. **Directors sell outside plans far more than executives.** **47%** of directors' sell dollars were
   unplanned, against **10%** for CEOs and 9% for other officers. One NVDA director (Mark Stevens, $1.9B) drives
   much of that, but even without him directors sell outside plans at **24%**, more than twice the executive rate.

6. **Selling fell in 2026, but unplanned selling looks like it rose. It didn't.** Total selling for
   Jan–Nov 2026 was **65% lower** than the same months of 2025 ($5.9B vs $16.9B), after a June–July 2025 peak of
   $9.6B driven by Bezos ($5.7B) and Oracle's Safra Catz ($1.8B). Unplanned selling appears to rise **27%**, but
   that is almost entirely the same NVDA director. **Without him, unplanned selling fell 38%.**

7. **Cluster selling is common; cluster buying never happened.** There were **173 cluster-sell events**
   (3+ insiders selling the same stock within 14 days) across all 16 companies, most at PLTR (21), GOOGL (19)
   and META (19). The largest was **12 Netflix insiders** in May 2025. There were **zero cluster buys**.

8. **Filings are almost always on time.** Form 4s are due within 2 business days. The median was **2 days**,
   and **4.2%** of filings (141) came in later than 4 calendar days.

### What this means

- **Ignore planned sales and look at unplanned ones,** especially by directors and at NVDA, PLTR and AVGO.
  Planned sales are scheduled months ahead and say little about what insiders expect.
- **Check who is behind a total before reading it as a trend.** Twice in this data, one person turned a total
  into a misleading story: Bezos in 2025 selling, and one director in 2026 unplanned selling.
- **For insider *buying* signals, this watchlist is the wrong one.** Mega-cap insiders are paid in stock and
  rarely buy. Small and mid-cap companies would be the place to look.

These findings describe what insiders did. They don't yet test whether the stock moved afterward (see
[What's next](#whats-next)).

---

## Dashboard

Built in Power BI Desktop on the BigQuery star schema (`powerbi/insider-trading-findings.pbix`).

| Page | Question it answers |
|---|---|
| **Overview** | Who is selling, how much, and how much was planned? |
| **Company deep dive** | What happened at one company? (drill-through from the Overview) |
| **Insider buying** | Who bought on the open market? (only 58 purchases, by 20 insiders) |
| **Signals** | Where are several insiders selling at once, or filing late? |

![Overview](docs/img/overview.png)
![Company deep dive](docs/img/company_deep_dive.png)
![Insider buying](docs/img/insider_buying.png)
![Signals](docs/img/signals.png)

---

## How the data is defined

- **Only open-market purchases (code P) and sales (code S) of actual shares count as buying or selling.** Stock
  grants, tax withholding and option exercises are compensation mechanics. Counting them would make every
  company look like it's under heavy insider selling.
- **Planned vs. unplanned:** a sale is *planned* when the filing marks it as made under a Rule 10b5-1 plan.
- **Cluster event:** 3 or more different insiders trading the same stock in the same direction within 14 days,
  keeping the peak day per company per month so one cluster isn't counted several times.
- **Role groups** (CEO, CFO, other officer, director, 10% owner) are derived from free-text job titles. For
  example, "CEO Amazon Web Services" is a division head, not the company CEO.
- **Insiders are identified by SEC ID (CIK),** because names are spelled differently from filing to filing.

---

## Architecture

```
SEC EDGAR ──Lambda (daily)──► S3 raw XML ──► Parquet ──► BigQuery star schema ──► Power BI
          └─backfill_history.py (2 years)─┘
```

| Part | What | Where |
|---|---|---|
| 1 | Daily ingest: Lambda + EventBridge + S3, deployed with Terraform (daily schedule currently paused) | `src/ingest`, `infrastructure/`, `bootstrap/` |
| 2 | Form 4 XML parser | `src/transform/form4.py` |
| 3 | 2-year backfill, Parquet build, BigQuery load + SQL models, Power BI | `scripts/`, `sql/`, `infrastructure/gcp`, `powerbi/` |

The BigQuery model is a star schema: `fct_insider_trades` with `dim_company`, `dim_insider` and `dim_date`,
plus two marts (`mart_monthly_flow`, `mart_cluster_events`). Details, design decisions and the full SQL
walkthrough are in [docs/warehouse_and_powerbi.md](docs/warehouse_and_powerbi.md).

**Tech:** Python · AWS Lambda, S3, EventBridge · Terraform · Google BigQuery (SQL) · Power BI (DAX) · pytest · GitHub Actions (CI)

Every pull request runs lint (ruff) and the 27 tests on GitHub Actions; see `.github/workflows/ci.yml`.

---

## Data quality and limitations

- **All 3,358 filings downloaded, with no failures.** 3,346 contain transactions. Every `trade_id` is unique,
  and the loader checks inside BigQuery that row counts match and every trade links to a company, insider and date.
- **3.4% of transactions have no price.** None of them are open-market buys or sells, so the buy/sell totals
  aren't affected.
- **14 transactions are dated more than a year before their filing or after it,** such as old trades reported
  late. They're kept as filed.
- **The watchlist is 16 mega-caps,** so the results describe large-company insiders, not the market as a whole.

---

## Quick start (Windows PowerShell)

```powershell
python -m venv .venv; .\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
pytest -q

copy .env.example .env                           # add your email and your GCP project ID
python scripts/backfill_history.py --years 2     # SEC -> data/raw  (resumable)
python scripts/build_trades.py                   # data/raw -> data/curated/trades.parquet
python scripts/load_bigquery.py                  # -> BigQuery dataset insider_trading
```

Then open `powerbi/insider-trading-findings.pbix` (or Power BI Desktop → Get data → Google BigQuery → `insider_trading`).

---

## What's next

- **Did the stock move after insiders sold?** Add daily prices and measure each stock's return 5, 30 and 90
  trading days after cluster sells and large unplanned sales, compared with the S&P 500.
- **Add small and mid-cap companies,** where insider buying is common enough to study.
- Orchestrate the daily S3 → BigQuery step with Airflow.
