-- Staging: typed, cleaned copies of the raw inputs.

CREATE OR REPLACE TABLE stg_acs_tract AS
SELECT
    state || county                         AS county_fips,
    state || county || tract                AS tract_geoid,
    NAME                                    AS tract_name,
    B11001_001E::INTEGER                    AS households,
    -- ACS uses large negative sentinels for suppressed values
    CASE WHEN B19013_001E > 0 THEN B19013_001E END::DOUBLE AS median_income,
    B19001_002E AS inc_lt10k,   B19001_003E AS inc_10_15k,  B19001_004E AS inc_15_20k,
    B19001_005E AS inc_20_25k,  B19001_006E AS inc_25_30k,  B19001_007E AS inc_30_35k,
    B19001_008E AS inc_35_40k,  B19001_009E AS inc_40_45k,  B19001_010E AS inc_45_50k,
    B19001_011E AS inc_50_60k,  B19001_012E AS inc_60_75k,  B19001_013E AS inc_75_100k,
    B19001_014E AS inc_100_125k, B19001_015E AS inc_125_150k, B19001_016E AS inc_150_200k,
    B19001_017E AS inc_200k_plus
FROM read_csv('{RAW}/acs_tracts.csv',
              types={'state': 'VARCHAR', 'county': 'VARCHAR', 'tract': 'VARCHAR'});

-- Census blocks for both vintages. Form 477 Dec 2020 and earlier use 2010 blocks;
-- Dec 2021 uses 2020 blocks, so each filing joins to its own vintage.
CREATE OR REPLACE TABLE stg_block AS
SELECT block_geoid, 2010 AS block_vintage,
       substr(block_geoid, 1, 5) AS county_fips, substr(block_geoid, 1, 11) AS tract_geoid, households
FROM read_csv('{RAW}/blocks_2010.csv', types={'block_geoid': 'VARCHAR'})
UNION ALL
SELECT block_geoid, 2020 AS block_vintage,
       substr(block_geoid, 1, 5) AS county_fips, substr(block_geoid, 1, 11) AS tract_geoid, households
FROM read_csv('{RAW}/blocks_2020.csv', types={'block_geoid': 'VARCHAR'});

-- FCC Form 477 consumer deployment records (already filtered to study counties)
CREATE OR REPLACE TABLE raw_fcc477 AS
SELECT * FROM read_parquet('{PROCESSED}/fcc477_filtered.parquet');

-- Detect each filing year's census-block vintage from the data instead of assuming it:
-- join the year's distinct blocks to both 2010 and 2020 blocks and keep the better match.
CREATE OR REPLACE TABLE dq_block_match AS
WITH yb AS (SELECT DISTINCT as_of_year, BlockCode FROM raw_fcc477),
m AS (
    SELECT yb.as_of_year,
           count(*)                                                    AS distinct_blocks,
           round(100.0 * count(b10.block_geoid) / count(*), 2)         AS pct_match_2010,
           round(100.0 * count(b20.block_geoid) / count(*), 2)         AS pct_match_2020
    FROM yb
    LEFT JOIN stg_block b10 ON b10.block_vintage = 2010 AND b10.block_geoid = yb.BlockCode
    LEFT JOIN stg_block b20 ON b20.block_vintage = 2020 AND b20.block_geoid = yb.BlockCode
    GROUP BY 1
)
SELECT m.*,
       (SELECT string_agg(DISTINCT source_file, ', ' ORDER BY source_file)
          FROM raw_fcc477 r WHERE r.as_of_year = m.as_of_year)        AS source_files,
       CASE WHEN pct_match_2020 > pct_match_2010 THEN 2020 ELSE 2010 END AS block_vintage,
       greatest(pct_match_2010, pct_match_2020)                       AS pct_matched
FROM m;

CREATE OR REPLACE TABLE stg_fcc477 AS
SELECT
    r.as_of_year,
    r.BlockCode                   AS block_geoid,
    v.block_vintage,
    substr(r.BlockCode, 1, 5)     AS county_fips,
    r.HocoFinal                   AS holding_company,
    r.ProviderName                AS provider_name,
    r.TechCode                    AS tech_code,
    CASE
        WHEN r.TechCode = 50                    THEN 'fiber'
        WHEN r.TechCode IN (40, 41, 42, 43)     THEN 'cable'
        WHEN r.TechCode = 70                    THEN 'fwa'   -- terrestrial fixed wireless
        WHEN r.TechCode IN (10, 11, 12, 20, 30) THEN 'dsl'
        WHEN r.TechCode = 60                    THEN 'satellite'
        ELSE 'other'
    END                           AS tech_group,
    r.MaxAdDown::DOUBLE           AS max_down_mbps,
    r.MaxAdUp::DOUBLE             AS max_up_mbps
FROM raw_fcc477 r
JOIN dq_block_match v USING (as_of_year);
