-- STAGING: one row per transaction, cleaned and enriched. A VIEW, so it's always in
-- sync with raw_trades and costs nothing to store. Everything downstream reads this,
-- never raw_trades directly. (If the raw format changes, only this file changes.)
CREATE OR REPLACE VIEW `{{ds}}.stg_trades` AS
SELECT
  trade_id,
  accession,
  form,
  form = '4/A' AS is_amendment,
  ticker,
  issuer_name,
  -- Names are spelled inconsistently across filings; the SEC CIK is a stable person id.
  COALESCE(insider_cik, UPPER(TRIM(insider))) AS insider_key,
  insider AS insider_name,
  all_insiders,
  role,
  is_director,
  is_officer,
  is_ten_percent_owner,
  -- Titles are free text ("Chair, President & CEO", "CEO Amazon Web Services", "See Remarks"),
  -- so group them: company CEO, CFO, other officers, then the checkbox roles.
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
  -- Insiders must file within 2 business days; late filers are worth a look.
  DATE_DIFF(filing_date, transaction_date, DAY) AS days_to_file,
  code,
  code_label,
  direction,
  -- Only P and S in the shares table are an insider CHOOSING to buy/sell at market.
  -- Grants (A), tax withholding (F), option exercises (M) are compensation mechanics.
  (code IN ('P', 'S') AND tx_table = 'non-derivative') AS is_open_market,
  shares,
  price,
  value,
  CASE direction WHEN 'A' THEN shares WHEN 'D' THEN -shares END AS signed_shares,
  -- Dollar flow from open-market trades only: + money in (buys), - money out (sells).
  -- Derivative rows are excluded because their "price" is an exercise price, not a market price.
  CASE
    WHEN code = 'P' AND tx_table = 'non-derivative' THEN value
    WHEN code = 'S' AND tx_table = 'non-derivative' THEN -value
  END AS net_value,
  shares_owned_after,
  CASE ownership WHEN 'D' THEN 'Direct' WHEN 'I' THEN 'Indirect' END AS ownership,
  planned_10b5_1,
  price_note
FROM `{{ds}}.raw_trades`;
