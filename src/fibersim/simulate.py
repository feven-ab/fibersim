"""Monthly market simulation and Monte Carlo wrapper.

Each month:
  1. 5G FWA availability follows the calendar ramp (capped by Form 477 coverage).
  2. Competitor rules check last month's fiber penetration and may cut prices.
  3. A random `reeval_rate` share of out-of-contract households re-shop and pick an
     option with the logit model; everyone else stays put.
  4. Launch promo (optional), tracked per customer: households that join fiber within
     `promo_window_months` of launch pay `promo_price` for their first `promo_months`
     months, then roll off individually. In their roll-off month a `promo_rolloff_churn`
     share leaves outright and the rest re-shop with probability `promo_end_reshop`.
  5. Fiber contribution margin = revenue - cost to serve x subscribers - install cost x
     gross adds (config `economics`).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from fibersim.agents import Households, build_households, fwa_share_at, load_tract_seed
from fibersim.choice import sample_choices, utilities
from fibersim.competitors import CompetitorState, update_competitors
from fibersim.config import FIBER, OPTIONS, load_config

CONTRACT_MONTHS = 12


def neighbor_fiber_share(hh: Households) -> np.ndarray:
    """Word-of-mouth signal: share of each agent's tract on fiber (agent's own choice included)."""
    on_fiber = np.bincount(hh.tract, weights=(hh.provider == FIBER).astype(float))
    size = np.bincount(hh.tract)
    return (on_fiber / np.maximum(size, 1))[hh.tract]


def rows_for(prices: np.ndarray, idx: np.ndarray) -> np.ndarray:
    """Prices for households `idx`: a shared (4,) vector, or their rows of an (n, 4) matrix."""
    return prices[idx] if np.ndim(prices) == 2 else prices


def step(hh: Households, prices, speeds, avail: np.ndarray, params: dict, cfg: dict,
         rng: np.random.Generator, reshop_prob: np.ndarray | float | None = None) -> int:
    """Advance households one month in place; return number of switches.

    prices: (4,) shared, or (n, 4) per household (e.g. promo vs list price for fiber).
    reshop_prob: per-household probability of re-shopping this month (default reeval_rate).
    """
    reshop_prob = params["reeval_rate"] if reshop_prob is None else reshop_prob
    hh.contract_left = np.maximum(hh.contract_left - 1, 0)
    shoppers = np.flatnonzero((rng.random(hh.n) < reshop_prob) & (hh.contract_left == 0))

    wom = neighbor_fiber_share(hh)[shoppers]
    v = utilities(hh.income[shoppers], hh.provider[shoppers], hh.tenure[shoppers], wom,
                  rows_for(prices, shoppers), speeds, avail[shoppers], params)
    new = sample_choices(v, rng)

    switch = new != hh.provider[shoppers]
    movers = shoppers[switch]
    hh.tenure += 1
    hh.provider[movers] = new[switch]
    hh.tenure[movers] = 0
    contract_share = np.array([cfg[o].get("contract_share", 0.0) for o in OPTIONS])
    signs = rng.random(len(movers)) < contract_share[hh.provider[movers]]
    hh.contract_left[movers] = np.where(signs, CONTRACT_MONTHS, 0)
    return len(movers)


def promo_rolloff_churn(hh: Households, prices, speeds, avail: np.ndarray, params: dict,
                        cfg: dict, rng: np.random.Generator, churn: float,
                        rolling: np.ndarray) -> np.ndarray:
    """Promo roll-off: a `churn` share of the households in `rolling` (fiber subscribers
    whose promo ends this month) leave, whatever the switching cost.

    Leavers pick among their non-fiber options with the logit model. Switching cost applies
    equally to every non-fiber option, so it doesn't affect which one they pick. Returns
    the indices of leavers.
    """
    on = np.flatnonzero(rolling)
    leave = on[rng.random(len(on)) < churn]
    if len(leave) == 0:
        return leave
    av = avail[leave].copy()
    av[:, FIBER] = False
    v = utilities(hh.income[leave], hh.provider[leave], hh.tenure[leave],
                  np.zeros(len(leave)), rows_for(prices, leave), speeds, av, params)
    hh.provider[leave] = sample_choices(v, rng)
    hh.tenure[leave] = 0
    contract_share = np.array([cfg[o].get("contract_share", 0.0) for o in OPTIONS])
    signs = rng.random(len(leave)) < contract_share[hh.provider[leave]]
    hh.contract_left[leave] = np.where(signs, CONTRACT_MONTHS + 1, 0)   # step() takes one off
    return leave


@dataclass
class PromoBook:
    """Per-customer launch promo. Households that join fiber in months 1..window pay
    `price` for their first `length` months (join month included), then roll off."""
    price: float
    window: int
    length: int
    left: np.ndarray        # promo months still to pay (0 = paying list price)
    had: np.ndarray         # ever received the promo (it's offered once per household)
    done: np.ndarray        # promo finished: rolled off, or left fiber while on promo

    @classmethod
    def from_config(cls, cfg: dict, n: int) -> "PromoBook | None":
        f = cfg["fiber"]
        if (f.get("promo_price") is None or f.get("promo_window_months", 0) <= 0
                or f.get("promo_months", 0) <= 0):
            return None
        return cls(float(f["promo_price"]), int(f["promo_window_months"]), int(f["promo_months"]),
                   np.zeros(n, int), np.zeros(n, bool), np.zeros(n, bool))

    def fiber_prices(self, on_fiber: np.ndarray, month: int, list_price: float) -> np.ndarray:
        """Fiber price each household faces this month: the promo price while paying it, and
        as the offer to eligible non-subscribers during the window; list price otherwise."""
        offer = ~on_fiber & ~self.had & (month <= self.window)
        promo = (on_fiber & (self.left > 0)) | offer
        return np.where(promo, self.price, list_price)

    def rolling_off(self, on_fiber: np.ndarray) -> np.ndarray:
        """Subscribers whose promo has ended: their first month at list price."""
        return on_fiber & self.had & (self.left == 0) & ~self.done

    def update(self, was_fiber: np.ndarray, now_fiber: np.ndarray, month: int) -> np.ndarray:
        """Book joins and leaves after this month's choices; return who pays promo this month."""
        new = now_fiber & ~was_fiber & ~self.had & (month <= self.window)
        self.left[new], self.had[new] = self.length, True
        left_fiber = was_fiber & ~now_fiber
        self.done[left_fiber & self.had] = True       # left during/after promo: no roll-off later
        self.left[left_fiber] = 0
        paying = now_fiber & (self.left > 0)
        self.left[paying] -= 1
        return paying


def run(hh: Households, cfg: dict, rng: np.random.Generator, launch_year: float | None = None,
        fwa_price: float | None = None, fwa_speed: float | None = None) -> pd.DataFrame:
    """Simulate `simulation.months` months after fiber launch; return one row per month."""
    launch_year = cfg["simulation"]["launch_year"] if launch_year is None else launch_year
    fwa_price = cfg["fwa"]["price"] if fwa_price is None else fwa_price
    fwa_speed = cfg["fwa"]["speed_mbps"] if fwa_speed is None else fwa_speed
    params, econ = cfg["choice"], cfg["economics"]
    speeds = np.array([cfg["fiber"]["speed_mbps"], cfg["cable"]["speed_mbps"], fwa_speed,
                       cfg["other"]["speed_mbps"]], dtype=float)
    list_price = float(cfg["fiber"]["price"])
    promo = PromoBook.from_config(cfg, hh.n)
    passed = hh.fiber_avail.sum()
    state = CompetitorState()
    rows, penetration = [], 0.0

    for month in range(cfg["simulation"]["months"] + 1):
        fwa_share = fwa_share_at(launch_year + month / 12, cfg["fwa"]["availability_ramp"])
        cuts = update_competitors(state, month, penetration, cfg["competitors"])
        market = np.array([list_price, cfg["cable"]["price"] - cuts.get("cable", 0),
                           fwa_price - cuts.get("fwa", 0), cfg["other"]["price"]], dtype=float)
        prices = market
        was_fiber = hh.provider == FIBER
        switches, n_rolling, n_churned = 0, 0, 0
        if promo is not None:
            prices = np.tile(market, (hh.n, 1))
            prices[:, FIBER] = promo.fiber_prices(was_fiber, month, list_price)
        if month > 0:                                   # month 0 = launch-day snapshot
            reshop, avail = None, hh.availability(fwa_share)
            rolling = promo.rolling_off(was_fiber) if promo is not None else None
            if rolling is not None and rolling.any():
                # Price shock for subscribers whose own promo just ended: a direct roll-off
                # churn share leaves outright; the rest re-shop with the elevated probability,
                # comparing the list price with competitors' current prices.
                promo.done |= rolling
                churn = cfg["fiber"].get("promo_rolloff_churn", 0.0)
                leavers = (promo_rolloff_churn(hh, prices, speeds, avail, params, cfg, rng, churn,
                                               rolling)
                           if churn > 0 else np.array([], dtype=int))
                n_rolling, n_churned = int(rolling.sum()), len(leavers)
                reshop = np.where(rolling, max(params["reeval_rate"],
                                               cfg["fiber"]["promo_end_reshop"]),
                                  params["reeval_rate"])
                reshop[leavers] = 0.0
                switches += len(leavers)
            switches += step(hh, prices, speeds, avail, params, cfg, rng, reshop)

        now_fiber = hh.provider == FIBER
        subs = np.bincount(hh.provider, minlength=len(OPTIONS)) * hh.scale
        gross_adds = int((now_fiber & ~was_fiber).sum()) * hh.scale
        penetration = subs[FIBER] / (passed * hh.scale) if passed else 0.0
        promo_subs = promo_adds = 0
        if promo is not None:
            had_before = promo.had.copy()
            promo_subs = int(promo.update(was_fiber, now_fiber, month).sum()) * hh.scale
            promo_adds = int((promo.had & ~had_before).sum()) * hh.scale
        revenue = (promo_subs * promo.price if promo is not None else 0) \
            + (subs[FIBER] - promo_subs) * list_price
        rows.append({
            "month": month,
            **{f"subs_{o}": int(s) for o, s in zip(OPTIONS, subs)},
            "households": hh.n * hh.scale,
            "fiber_passed": int(passed * hh.scale),
            "fiber_penetration": penetration,
            "fiber_price": list_price, "cable_price": market[1], "fwa_price": market[2],
            "fiber_promo_subs": promo_subs,
            "fiber_promo_adds": promo_adds,
            "fiber_rolloffs": n_rolling * hh.scale,
            "fiber_rolloff_churned": n_churned * hh.scale,
            "fiber_gross_adds": gross_adds,
            "fiber_revenue": revenue,
            "fiber_margin": revenue - econ["cost_to_serve_monthly"] * subs[FIBER]
                            - econ["install_cost"] * gross_adds,
            "fwa_available_share": fwa_share,
            "switches": switches * hh.scale,
        })
    df = pd.DataFrame(rows)
    df["fiber_revenue_cum"] = df["fiber_revenue"].cumsum()
    df["fiber_margin_cum"] = df["fiber_margin"].cumsum()
    return df


def monte_carlo(seed_df: pd.DataFrame, cfg: dict, n_runs: int | None = None,
                launch_year: float | None = None) -> pd.DataFrame:
    """Repeat `run` with fresh agents, choice noise and FWA price/speed draws."""
    n_runs = n_runs or cfg["simulation"]["n_runs"]
    out = []
    for r in range(n_runs):
        rng = np.random.default_rng([cfg["simulation"]["seed"], r])
        hh = build_households(seed_df, cfg, rng, launch_year)
        fwa_price = rng.uniform(*cfg["fwa"]["price_range"])
        fwa_speed = rng.uniform(*cfg["fwa"]["speed_range"])
        out.append(run(hh, cfg, rng, launch_year, fwa_price, fwa_speed).assign(run=r))
    return pd.concat(out, ignore_index=True)


def summarize(mc: pd.DataFrame, metrics=("fiber_penetration", "subs_fiber", "fiber_revenue",
                                         "fiber_revenue_cum", "fiber_margin_cum")) -> pd.DataFrame:
    """P10 / P50 / P90 bands per month."""
    g = mc.groupby("month")[list(metrics)]
    return pd.concat({"p10": g.quantile(0.1), "p50": g.quantile(0.5), "p90": g.quantile(0.9)},
                     axis=1).swaplevel(axis=1).sort_index(axis=1)


if __name__ == "__main__":
    import time

    cfg = load_config()
    t = time.perf_counter()
    mc = monte_carlo(load_tract_seed("27109"), cfg)
    print(f"{cfg['simulation']['n_runs']} runs in {time.perf_counter() - t:.1f}s")
    print(summarize(mc).iloc[[0, 6, 12, 24, 36]].round(3))
