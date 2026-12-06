-- Block-level availability by technology, then household-weighted market coverage.
-- "Broadband-grade" = at least 25/3 Mbps advertised (the FCC benchmark in 2020-21).

CREATE OR REPLACE TABLE block_tech AS
SELECT
    as_of_year, block_vintage, block_geoid, county_fips, tech_group,
    max(max_down_mbps)                                 AS max_down_mbps,
    max(max_up_mbps)                                   AS max_up_mbps,
    count(DISTINCT holding_company)                    AS n_providers,
    bool_or(max_down_mbps >= 25 AND max_up_mbps >= 3)  AS broadband_grade
FROM stg_fcc477
GROUP BY ALL;

CREATE OR REPLACE TABLE market_tech_availability AS
WITH hh AS (
    SELECT block_vintage, county_fips, sum(households) AS hh_total FROM stg_block GROUP BY ALL
)
SELECT
    bt.as_of_year,
    bt.county_fips,
    bt.tech_group,
    any_value(hh.hh_total)                                            AS hh_total,
    sum(b.households)                                                 AS hh_any,
    coalesce(sum(b.households) FILTER (WHERE bt.broadband_grade), 0)  AS hh_25_3,
    round(100.0 * sum(b.households) / any_value(hh.hh_total), 1)      AS pct_hh_any,
    round(100.0 * coalesce(sum(b.households) FILTER (WHERE bt.broadband_grade), 0)
          / any_value(hh.hh_total), 1)                                AS pct_hh_25_3,
    -- median best advertised download speed across populated blocks with this tech
    quantile_cont(bt.max_down_mbps, 0.5) FILTER (WHERE b.households > 0) AS median_max_down_mbps
FROM block_tech bt
JOIN stg_block b USING (block_vintage, block_geoid)
JOIN hh ON hh.county_fips = bt.county_fips AND hh.block_vintage = bt.block_vintage
GROUP BY bt.as_of_year, bt.county_fips, bt.tech_group;

-- Who builds fiber where: identifies overbuilder entry (e.g. Metronet)
CREATE OR REPLACE TABLE market_fiber_providers AS
SELECT f.as_of_year, f.county_fips, f.holding_company,
       sum(b.households)    AS hh_passed,
       max(f.max_down_mbps) AS max_down_mbps
FROM (SELECT as_of_year, block_vintage, county_fips, block_geoid, holding_company,
             max(max_down_mbps) AS max_down_mbps
      FROM stg_fcc477 WHERE tech_group = 'fiber' GROUP BY ALL) f
JOIN stg_block b USING (block_vintage, block_geoid)
GROUP BY ALL;
