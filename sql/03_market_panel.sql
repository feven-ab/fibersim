-- One row per market: demographics + technology availability (the simulator's input).

CREATE OR REPLACE TABLE market_panel AS
WITH acs AS (
    SELECT county_fips,
           sum(households) AS households_2024,
           -- household-weighted mean of tract medians (an approximation of county median)
           sum(median_income * households) FILTER (WHERE median_income IS NOT NULL)
             / sum(households) FILTER (WHERE median_income IS NOT NULL) AS hh_wtd_median_income
    FROM stg_acs_tract GROUP BY 1
),
avail AS (
    SELECT county_fips,
        max(pct_hh_25_3) FILTER (WHERE tech_group = 'fiber' AND as_of_year = 2020) AS fiber_pct_2020,
        max(pct_hh_25_3) FILTER (WHERE tech_group = 'fiber' AND as_of_year = 2021) AS fiber_pct_2021,
        max(pct_hh_25_3) FILTER (WHERE tech_group = 'cable' AND as_of_year = 2021) AS cable_pct_2021,
        max(pct_hh_25_3) FILTER (WHERE tech_group = 'fwa'   AND as_of_year = 2021) AS fwa_pct_2021,
        max(median_max_down_mbps) FILTER (WHERE tech_group = 'fiber' AND as_of_year = 2021) AS fiber_median_down,
        max(median_max_down_mbps) FILTER (WHERE tech_group = 'cable' AND as_of_year = 2021) AS cable_median_down,
        max(median_max_down_mbps) FILTER (WHERE tech_group = 'fwa'   AND as_of_year = 2021) AS fwa_median_down
    FROM market_tech_availability GROUP BY 1
)
SELECT acs.*, avail.* EXCLUDE (county_fips),
       round(coalesce(fiber_pct_2021, 0) - coalesce(fiber_pct_2020, 0), 1) AS fiber_pct_change_20_21
FROM acs LEFT JOIN avail USING (county_fips);

-- Tract-level agent seed: households, income distribution, and share of
-- households with broadband-grade fiber / cable, and any fixed wireless (Dec 2021).
-- Dec 2021 is on 2020 blocks, which nest in the 2020 tracts the 2024 ACS uses.
CREATE OR REPLACE TABLE tract_agents_seed AS
WITH tract_hh AS (
    SELECT tract_geoid, sum(households) AS hh_2020 FROM stg_block WHERE block_vintage = 2020 GROUP BY 1
),
tract_cov AS (
    SELECT b.tract_geoid,
           sum(b.households) FILTER (WHERE bt.tech_group = 'fiber' AND bt.broadband_grade) AS hh_fiber,
           sum(b.households) FILTER (WHERE bt.tech_group = 'cable' AND bt.broadband_grade) AS hh_cable,
           -- any speed: Form 477 fixed wireless is only an UPPER BOUND on where modern
           -- 5G home internet can be sold; its speed/price come from assumptions.yaml
           sum(b.households) FILTER (WHERE bt.tech_group = 'fwa')                          AS hh_fwa
    FROM block_tech bt JOIN stg_block b USING (block_vintage, block_geoid)
    WHERE bt.as_of_year = 2021
    GROUP BY 1
)
SELECT a.*,
       least(coalesce(c.hh_fiber, 0) / nullif(t.hh_2020, 0), 1) AS fiber_cov_2021,
       least(coalesce(c.hh_cable, 0) / nullif(t.hh_2020, 0), 1) AS cable_cov_2021,
       least(coalesce(c.hh_fwa,   0) / nullif(t.hh_2020, 0), 1) AS fwa_cov_2021
FROM stg_acs_tract a
LEFT JOIN tract_hh t USING (tract_geoid)
LEFT JOIN tract_cov c USING (tract_geoid);
