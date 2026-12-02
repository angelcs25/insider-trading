-- Staging view: cleans and enriches raw_trades. Every other model reads from here.
CREATE OR REPLACE VIEW `{{ds}}.stg_trades` AS
SELECT
  trade_id,
  accession,
  form,
  form = '4/A' AS is_amendment,
  ticker,
  issuer_name,
  -- CIK is stable; names are spelled differently across filings
  COALESCE(insider_cik, UPPER(TRIM(insider))) AS insider_key,
  insider AS insider_name,
  all_insiders,
  role,
  is_director,
  is_officer,
  is_ten_percent_owner,
  -- "CEO Amazon Web Services" is a division head, not the company CEO
  CASE
    WHEN REGEXP_CONTAINS(UPPER(role), r'CHIEF EXECUTIVE OFFICER')
      OR (REGEXP_CONTAINS(UPPER(role), r'\bCEO\b') AND NOT REGEXP_CONTAINS(UPPER(role), r'^CEO\s+\w')) THEN 'CEO'
    WHEN REGEXP_CONTAINS(UPPER(role), r'CHIEF FINANCIAL OFFICER|\bCFO\b') THEN 'CFO'
    WHEN is_officer OR REGEXP_CONTAINS(UPPER(role), r'CHIEF|PRESIDENT|\bCEO\b|OFFICER|\bVP\b') THEN 'Other officer'
    WHEN is_director THEN 'Director'
    WHEN is_ten_percent_owner THEN '10% owner'
    ELSE 'Other'
  END AS role_group,
  tx_table,
  security,
  transaction_date,
  filing_date,
  -- Form 4 is due within 2 business days
  DATE_DIFF(filing_date, transaction_date, DAY) AS days_to_file,
  code,
  code_label,
  direction,
  -- only P/S on shares are real buy/sell decisions (not grants, tax withholding, exercises)
  (code IN ('P', 'S') AND tx_table = 'non-derivative') AS is_open_market,
  shares,
  price,
  value,
  CASE direction WHEN 'A' THEN shares WHEN 'D' THEN -shares END AS signed_shares,
  -- + buys, - sells; derivative prices are exercise prices, so they are left out
  CASE
    WHEN code = 'P' AND tx_table = 'non-derivative' THEN value
    WHEN code = 'S' AND tx_table = 'non-derivative' THEN -value
  END AS net_value,
  shares_owned_after,
  CASE ownership WHEN 'D' THEN 'Direct' WHEN 'I' THEN 'Indirect' END AS ownership,
  planned_10b5_1,
  price_note
FROM `{{ds}}.raw_trades`;
