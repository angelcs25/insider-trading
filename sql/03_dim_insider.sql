-- DIMENSION: one row per insider (person or entity), described by their LATEST filing.
CREATE OR REPLACE TABLE `{{ds}}.dim_insider` AS
WITH ranked AS (
  SELECT
    *,
    ROW_NUMBER() OVER (PARTITION BY insider_key ORDER BY filing_date DESC, trade_id DESC) AS rn
  FROM `{{ds}}.stg_trades`
)
SELECT
  insider_key,
  insider_name,
  ticker AS primary_ticker,
  role,
  role_group,
  is_director,
  is_officer,
  is_ten_percent_owner
FROM ranked
WHERE rn = 1;
