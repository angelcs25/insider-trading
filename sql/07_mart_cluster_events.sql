-- 3+ different insiders trading the same direction within 14 days
CREATE OR REPLACE TABLE `{{ds}}.mart_cluster_events` AS
WITH daily AS (
  SELECT
    ticker,
    code,
    transaction_date,
    insider_key,
    SUM(value) AS value
  FROM `{{ds}}.stg_trades`
  WHERE is_open_market AND transaction_date IS NOT NULL
  GROUP BY ticker, code, transaction_date, insider_key
),
windows AS (
  SELECT
    a.ticker,
    a.code,
    a.transaction_date AS window_end,
    COUNT(DISTINCT b.insider_key) AS insiders,
    ROUND(SUM(b.value), 2) AS window_value
  FROM (SELECT DISTINCT ticker, code, transaction_date FROM daily) AS a
  JOIN daily AS b
    ON b.ticker = a.ticker
   AND b.code = a.code
   AND b.transaction_date BETWEEN DATE_SUB(a.transaction_date, INTERVAL 13 DAY) AND a.transaction_date
  GROUP BY a.ticker, a.code, a.transaction_date
)
SELECT
  ticker,
  IF(code = 'P', 'Cluster buy', 'Cluster sell') AS event_type,
  window_end,
  insiders,
  window_value
FROM windows
WHERE insiders >= 3
-- overlapping windows repeat the same cluster; keep the peak day per month
QUALIFY ROW_NUMBER() OVER (
  PARTITION BY ticker, code, DATE_TRUNC(window_end, MONTH)
  ORDER BY insiders DESC, window_value DESC
) = 1;
