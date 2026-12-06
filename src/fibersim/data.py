"""Data acquisition: Census ACS (API) and FCC Form 477 (manually downloaded CSVs).

Raw files land in data/raw/; everything downstream is built in DuckDB from sql/.
"""
from __future__ import annotations

import os
from pathlib import Path

import pandas as pd
import requests
import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data" / "raw"
PROCESSED = ROOT / "data" / "processed"
DB_PATH = PROCESSED / "fibersim.duckdb"

# B19001: household income distribution (16 brackets); B19013: median HH income; B11001: households
INCOME_BRACKETS = [f"B19001_{i:03d}E" for i in range(2, 18)]
ACS_VARS = ["B11001_001E", "B19013_001E", *INCOME_BRACKETS]


def load_markets() -> dict:
    with open(ROOT / "config" / "markets.yaml") as f:
        return yaml.safe_load(f)


def _census_key() -> str:
    load_dotenv(ROOT / ".env")
    key = os.getenv("CENSUS_API_KEY")
    if not key:
        raise RuntimeError("CENSUS_API_KEY missing: add it to .env")
    return key


def fetch_acs_tracts(state: str, county: str, year: int) -> pd.DataFrame:
    """Tract-level households, median income and income-bracket counts for one county."""
    url = f"https://api.census.gov/data/{year}/acs/acs5"
    params = {
        "get": ",".join(["NAME", *ACS_VARS]),
        "for": "tract:*",
        "in": f"state:{state} county:{county}",
        "key": _census_key(),
    }
    r = requests.get(url, params=params, timeout=60)
    r.raise_for_status()
    rows = r.json()
    df = pd.DataFrame(rows[1:], columns=rows[0])
    for c in ACS_VARS:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df


def download_acs() -> Path:
    """Pull tract-level ACS for every study market and save to data/raw/acs_tracts.csv."""
    cfg = load_markets()
    frames = []
    for fips in cfg["markets"]:
        frames.append(fetch_acs_tracts(fips[:2], fips[2:], cfg["acs_year"]))
    out = RAW / "acs_tracts.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    pd.concat(frames).to_csv(out, index=False)
    return out




# ---------------------------------------------------------------- census blocks
# Form 477 switched geography: Dec 2020 and earlier use 2010 census blocks,
# Dec 2021 uses 2020 census blocks. Each filing year is joined to its own vintage.
BLOCK_SOURCES = {
    2010: ("https://api.census.gov/data/2010/dec/sf1", "H003002"),  # occupied housing units
    2020: ("https://api.census.gov/data/2020/dec/pl", "H1_002N"),   # occupied housing units
}


def download_blocks(vintage: int) -> Path:
    """Decennial occupied housing units (= households) by census block.

    This is the denominator for "% of households with technology X available".
    """
    url, var = BLOCK_SOURCES[vintage]
    frames = []
    for fips in load_markets()["markets"]:
        r = requests.get(
            url,
            params={"get": var, "for": "block:*",
                    "in": f"state:{fips[:2]} county:{fips[2:]} tract:*", "key": _census_key()},
            timeout=120,
        )
        r.raise_for_status()
        rows = r.json()
        frames.append(pd.DataFrame(rows[1:], columns=rows[0]))
    df = pd.concat(frames)
    df["block_geoid"] = df["state"] + df["county"] + df["tract"] + df["block"]
    df["households"] = pd.to_numeric(df[var])
    out = RAW / f"blocks_{vintage}.csv"
    df[["block_geoid", "households"]].to_csv(out, index=False)
    return out


# ---------------------------------------------------------------- FCC Form 477
FCC_COLS = ["HocoFinal", "ProviderName", "BlockCode", "TechCode", "Consumer", "MaxAdDown", "MaxAdUp"]


def extract_fcc477(chunksize: int = 1_000_000) -> Path:
    """Stream each state zip in data/raw/fcc477/, keep consumer records in study counties.

    Reads straight from the zip (no unzip to disk) and writes one filtered parquet
    file that sql/01_staging.sql loads. File names look like MN-Fixed-Dec2021.zip.
    """
    import re
    import zipfile

    counties = set(load_markets()["markets"])
    zips = sorted((RAW / "fcc477").glob("*-Fixed-Dec*.zip"))
    if not zips:
        raise FileNotFoundError("No Form 477 zips in data/raw/fcc477/")
    frames = []
    for zp in zips:
        year = int(re.search(r"Dec(\d{4})", zp.name).group(1))
        with zipfile.ZipFile(zp) as zf:
            csv_name = next(n for n in zf.namelist() if n.lower().endswith(".csv"))
            with zf.open(csv_name) as fh:
                for chunk in pd.read_csv(fh, usecols=FCC_COLS, dtype={"BlockCode": str},
                                         chunksize=chunksize, encoding="latin-1"):
                    keep = chunk["BlockCode"].str[:5].isin(counties) & (chunk["Consumer"] == 1)
                    if keep.any():
                        frames.append(chunk.loc[keep].assign(as_of_year=year, source_file=csv_name))
        print(f"  {zp.name}: done")
    out = PROCESSED / "fcc477_filtered.parquet"
    out.parent.mkdir(parents=True, exist_ok=True)
    pd.concat(frames, ignore_index=True).to_parquet(out, index=False)
    return out


if __name__ == "__main__":
    print("wrote", download_acs())
    print("wrote", download_blocks(2010))
    print("wrote", download_blocks(2020))
    print("wrote", extract_fcc477())
