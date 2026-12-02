-- One row per company
CREATE OR REPLACE TABLE `{{ds}}.dim_company` AS
SELECT
  ticker,
  MAX_BY(issuer_name, filing_date) AS company_name,
  MIN(filing_date) AS first_filing_date,
  MAX(filing_date) AS last_filing_date,
  COUNT(DISTINCT accession) AS filings,
  COUNT(DISTINCT insider_key) AS insiders
FROM `{{ds}}.stg_trades`
GROUP BY ticker;
