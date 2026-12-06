-- Fiber build age per market from the Form 477 history (Dec 2016, 2018, 2020, 2021).
--
-- Two coverage series per market:
--   all_fiber     : % of households with broadband-grade (>=25/3) fiber from ANY provider
--   lead_provider : % of households passed by the market's largest fiber provider in Dec 2021
--                   (e.g. Metronet in Rochester). The simulator models one fiber entrant,
--                   so this series is the one used for calibration.
--
-- Method (kept deliberately simple):
--   1. Make coverage monotone with a running max: fiber is rarely removed, so dips between
--      filings are treated as reporting noise (provider / methodology changes).
--   2. Build year = when coverage first reached HALF of its Dec-2021 level, by linear
--      interpolation between filings (the "median household" date of today's footprint).
--   3. If coverage was already >= half at the first filing (Dec 2016) the build is
--      left-censored: we only know it was 2016 or earlier (flagged; reported as 2016).

CREATE OR REPLACE TABLE market_lead_fiber_provider AS
SELECT county_fips, holding_company AS lead_provider, hh_passed AS lead_hh_passed_2021
FROM market_fiber_providers
WHERE as_of_year = 2021
QUALIFY row_number() OVER (PARTITION BY county_fips ORDER BY hh_passed DESC) = 1;

CREATE OR REPLACE TABLE market_fiber_history AS
WITH hh AS (
    SELECT block_vintage, county_fips, sum(households) AS hh_total FROM stg_block GROUP BY ALL
),
years AS (
    SELECT DISTINCT as_of_year, block_vintage FROM stg_fcc477
),
grid AS (
    SELECT m.county_fips, y.as_of_year, y.block_vintage
    FROM (SELECT DISTINCT county_fips FROM stg_block) m CROSS JOIN years y
),
series AS (
    SELECT g.county_fips, g.as_of_year, 'all_fiber' AS series,
           coalesce(a.pct_hh_25_3, 0) AS pct_reported
    FROM grid g
    LEFT JOIN market_tech_availability a
           ON a.county_fips = g.county_fips AND a.as_of_year = g.as_of_year AND a.tech_group = 'fiber'
    UNION ALL
    SELECT g.county_fips, g.as_of_year, 'lead_provider' AS series,
           round(100.0 * coalesce(p.hh_passed, 0) / hh.hh_total, 1) AS pct_reported
    FROM grid g
    JOIN market_lead_fiber_provider l USING (county_fips)
    JOIN hh ON hh.county_fips = g.county_fips AND hh.block_vintage = g.block_vintage
    LEFT JOIN market_fiber_providers p
           ON p.county_fips = g.county_fips AND p.as_of_year = g.as_of_year
          AND p.holding_company = l.lead_provider
)
SELECT *,
       max(pct_reported) OVER (PARTITION BY county_fips, series ORDER BY as_of_year
                               ROWS UNBOUNDED PRECEDING) AS pct_monotone
FROM series;

CREATE OR REPLACE TABLE market_build_age AS
WITH h AS (
    SELECT *,
           lag(as_of_year)   OVER w AS prev_year,
           lag(pct_monotone) OVER w AS prev_pct,
           last_value(pct_monotone) OVER (PARTITION BY county_fips, series ORDER BY as_of_year
               ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING) AS pct_latest
    FROM market_fiber_history
    WINDOW w AS (PARTITION BY county_fips, series ORDER BY as_of_year)
),
crossing AS (
    SELECT *
    FROM h
    WHERE pct_monotone >= 0.5 * pct_latest AND pct_latest > 0
    QUALIFY row_number() OVER (PARTITION BY county_fips, series ORDER BY as_of_year) = 1
)
SELECT
    county_fips,
    series,
    pct_latest                                                 AS pct_2021,
    prev_year IS NULL                                          AS left_censored,
    round(CASE
        WHEN prev_year IS NULL THEN as_of_year                 -- already past half at first filing
        ELSE prev_year + (0.5 * pct_latest - prev_pct)
                         / nullif(pct_monotone - prev_pct, 0) * (as_of_year - prev_year)
    END, 1)                                                    AS est_build_year,
    -- build age at the end of the observed data; filing labels mean "December of that year"
    round(2021 - est_build_year, 1)                            AS build_age_years_dec2021
FROM crossing;
