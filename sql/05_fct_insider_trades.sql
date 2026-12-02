-- Fact table: one row per transaction
CREATE OR REPLACE TABLE `{{ds}}.fct_insider_trades`
PARTITION BY DATE_TRUNC(transaction_date, MONTH)
CLUSTER BY ticker, code
AS
SELECT
  trade_id,
  accession,
  ticker,
  insider_key,
  transaction_date,
  filing_date,
  days_to_file,
  form,
  is_amendment,
  tx_table,
  security,
  code,
  code_label,
  direction,
  is_open_market,
  planned_10b5_1,
  ownership,
  shares,
  signed_shares,
  price,
  value,
  net_value,
  shares_owned_after
FROM `{{ds}}.stg_trades`
WHERE transaction_date IS NOT NULL;
