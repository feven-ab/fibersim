"""Household agents built from the tract_agents_seed table (Census ACS + FCC Form 477).

Each agent stands for `agent_scale` real households. Agents carry income, the tract they
live in (their "neighborhood" for word of mouth), which options they can buy, their
current provider, tenure, and months left on any contract.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from fibersim.config import CABLE, FIBER, FWA, OPTIONS, OTHER
from fibersim.data import PROCESSED

# ACS B19001 income brackets ($/year). The open top bracket is capped at $300k.
INCOME_COLS = [
    "inc_lt10k", "inc_10_15k", "inc_15_20k", "inc_20_25k", "inc_25_30k", "inc_30_35k",
    "inc_35_40k", "inc_40_45k", "inc_45_50k", "inc_50_60k", "inc_60_75k", "inc_75_100k",
    "inc_100_125k", "inc_125_150k", "inc_150_200k", "inc_200k_plus",
]
INCOME_EDGES = np.array([5_000, 10_000, 15_000, 20_000, 25_000, 30_000, 35_000, 40_000, 45_000,
                         50_000, 60_000, 75_000, 100_000, 125_000, 150_000, 200_000, 300_000])


@dataclass
class Households:
    tract: np.ndarray            # int tract index (neighborhood for word of mouth)
    income: np.ndarray           # $/year
    fiber_avail: np.ndarray      # bool, in the fiber footprint
    cable_avail: np.ndarray      # bool
    fwa_cap: np.ndarray          # float in [0,1]: Form 477 fixed-wireless coverage of tract (upper bound)
    fwa_draw: np.ndarray         # float U(0,1): fixed per-agent draw for when 5G FWA reaches them
    provider: np.ndarray         # int index into OPTIONS
    tenure: np.ndarray           # months with current provider
    contract_left: np.ndarray    # months remaining on contract (0 = free to switch)
    scale: int                   # real households per agent

    @property
    def n(self) -> int:
        return len(self.income)

    def fwa_available(self, fwa_share: float) -> np.ndarray:
        """5G FWA availability when `fwa_share` of all households can buy it.

        Within a tract the share reached is min(fwa_share, Form 477 coverage); agents get
        it in a fixed random order (fwa_draw), so availability only grows over time.
        """
        reach = np.minimum(fwa_share, self.fwa_cap)
        return self.fwa_draw < reach

    def availability(self, fwa_share: float) -> np.ndarray:
        """(n, 4) bool matrix of options each agent can buy this month."""
        avail = np.zeros((self.n, len(OPTIONS)), dtype=bool)
        avail[:, FIBER] = self.fiber_avail
        avail[:, CABLE] = self.cable_avail
        avail[:, FWA] = self.fwa_available(fwa_share)
        avail[:, OTHER] = True
        return avail


def load_tract_seed(county_fips: str) -> pd.DataFrame:
    """Tract seed rows for one county, from the parquet export of tract_agents_seed
    (written by `python -m fibersim.pipeline`)."""
    df = pd.read_parquet(PROCESSED / "tract_agents_seed.parquet")
    df = df[(df.county_fips == county_fips) & (df.households > 0)]
    return df.sort_values("tract_geoid").reset_index(drop=True)


def fwa_share_at(year: float, ramp: dict) -> float:
    """Linear interpolation of the 5G FWA availability ramp by calendar year."""
    years = np.array(sorted(int(y) for y in ramp))
    shares = np.array([ramp[y] if y in ramp else ramp[str(y)] for y in years], dtype=float)
    return float(np.interp(year, years, shares))


def build_households(seed: pd.DataFrame, cfg: dict, rng: np.random.Generator,
                     launch_year: float | None = None) -> Households:
    """Create agents from a tract seed table.

    seed needs: households, INCOME_COLS, fiber_cov_2021, cable_cov_2021, fwa_cov_2021.
    """
    scale = int(cfg["simulation"]["agent_scale"])
    launch_year = cfg["simulation"]["launch_year"] if launch_year is None else launch_year

    n_per_tract = np.maximum(np.rint(seed["households"].to_numpy() / scale), 0).astype(int)
    tract = np.repeat(np.arange(len(seed)), n_per_tract)
    n = len(tract)

    # income: draw ACS bracket by tract distribution, then uniform within bracket
    counts = seed[INCOME_COLS].fillna(0).to_numpy(dtype=float)
    probs = counts / np.where(counts.sum(1, keepdims=True) > 0, counts.sum(1, keepdims=True), 1)
    probs[counts.sum(1) == 0] = 1 / len(INCOME_COLS)
    cdf = probs.cumsum(1)[tract]
    bracket = (rng.random(n)[:, None] > cdf).sum(1).clip(0, len(INCOME_COLS) - 1)
    lo, hi = INCOME_EDGES[bracket], INCOME_EDGES[bracket + 1]
    income = lo + rng.random(n) * (hi - lo)

    def cov(col: str) -> np.ndarray:
        return seed[col].fillna(0).clip(0, 1).to_numpy()[tract]

    fiber_avail = rng.random(n) < cov("fiber_cov_2021")
    cable_avail = rng.random(n) < cov("cable_cov_2021")
    fwa_cap = cov("fwa_cov_2021")
    fwa_draw = rng.random(n)

    hh = Households(tract=tract, income=income, fiber_avail=fiber_avail, cable_avail=cable_avail,
                    fwa_cap=fwa_cap, fwa_draw=fwa_draw,
                    provider=np.full(n, OTHER), tenure=np.zeros(n, dtype=int),
                    contract_left=np.zeros(n, dtype=int), scale=scale)

    # pre-launch providers: configured shares renormalized over what each agent can buy
    avail = hh.availability(fwa_share_at(launch_year, cfg["fwa"]["availability_ramp"]))
    avail[:, FIBER] = False                     # fiber has not launched yet
    w = np.array([0.0] + [cfg["initial_shares"][o] for o in OPTIONS[1:]]) * avail
    w /= w.sum(1, keepdims=True)
    hh.provider = (rng.random(n)[:, None] > w.cumsum(1)).sum(1).clip(0, len(OPTIONS) - 1)

    hh.tenure = rng.integers(0, 121, n)         # ASSUMPTION: tenure uniform 0-10 years
    on_contract = rng.random(n) < np.array(
        [cfg[o].get("contract_share", 0.0) for o in OPTIONS])[hh.provider]
    hh.contract_left = np.where(on_contract, rng.integers(1, 13, n), 0)
    return hh
