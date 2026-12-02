-- MART: "cluster" events: 3+ DIFFERENT insiders at the same company trading the same
-- direction on the open market within 14 days. Clustered insider BUYING is one of the
-- better-studied insider signals; clustered discretionary SELLING is worth a look too.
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
  -- for every trading day, look back over the previous 14 days for the same ticker+direction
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
-- Overlapping 14-day windows describe the SAME cluster several times. Keep one row per
-- ticker, direction and month: the day with the most insiders (then the most dollars).
QUALIFY ROW_NUMBER() OVER (
  PARTITION BY ticker, code, DATE_TRUNC(window_end, MONTH)
  ORDER BY insiders DESC, window_value DESC
) = 1;
