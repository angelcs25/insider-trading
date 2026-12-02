-- MART: pre-aggregated monthly buy/sell flow per company. Small, fast, and the source
-- for the trend chart; also handy if you ever switch Power BI to DirectQuery.
CREATE OR REPLACE TABLE `{{ds}}.mart_monthly_flow` AS
SELECT
  ticker,
  DATE_TRUNC(transaction_date, MONTH) AS month_start,
  COUNTIF(code = 'P') AS buy_trades,
  COUNTIF(code = 'S') AS sell_trades,
  COUNT(DISTINCT IF(code = 'P', insider_key, NULL)) AS distinct_buyers,
  COUNT(DISTINCT IF(code = 'S', insider_key, NULL)) AS distinct_sellers,
  ROUND(SUM(IF(code = 'P', value, 0)), 2) AS buy_value,
  ROUND(SUM(IF(code = 'S', value, 0)), 2) AS sell_value,
  ROUND(SUM(net_value), 2) AS net_value,
  -- Sales under a pre-scheduled 10b5-1 plan say little; DISCRETIONARY sales are the signal.
  ROUND(SUM(IF(code = 'S' AND NOT planned_10b5_1, value, 0)), 2) AS discretionary_sell_value,
  SAFE_DIVIDE(COUNTIF(code = 'S' AND planned_10b5_1), COUNTIF(code = 'S')) AS pct_sells_10b5_1
FROM `{{ds}}.stg_trades`
WHERE is_open_market AND transaction_date IS NOT NULL
GROUP BY ticker, month_start;
