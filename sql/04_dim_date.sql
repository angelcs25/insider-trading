-- DIMENSION: a calendar. Power BI time intelligence (YTD, prior period) needs one
-- continuous date table with no gaps, so we generate it instead of deriving it from trades.
CREATE OR REPLACE TABLE `{{ds}}.dim_date` AS
WITH bounds AS (
  SELECT
    DATE_TRUNC(MIN(LEAST(transaction_date, filing_date)), YEAR) AS d0,
    LAST_DAY(MAX(GREATEST(transaction_date, filing_date)), YEAR) AS d1
  FROM `{{ds}}.stg_trades`
)
SELECT
  d AS date,
  EXTRACT(YEAR FROM d) AS year,
  EXTRACT(QUARTER FROM d) AS quarter,
  CONCAT(CAST(EXTRACT(YEAR FROM d) AS STRING), '-Q', CAST(EXTRACT(QUARTER FROM d) AS STRING)) AS year_quarter,
  EXTRACT(MONTH FROM d) AS month,
  FORMAT_DATE('%b', d) AS month_name,
  FORMAT_DATE('%Y-%m', d) AS year_month,
  DATE_TRUNC(d, MONTH) AS month_start,
  DATE_TRUNC(d, WEEK(MONDAY)) AS week_start,
  FORMAT_DATE('%a', d) AS weekday_name,
  EXTRACT(DAYOFWEEK FROM d) NOT IN (1, 7) AS is_weekday
FROM bounds, UNNEST(GENERATE_DATE_ARRAY(d0, d1)) AS d;
