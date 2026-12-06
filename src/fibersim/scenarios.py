"""Phase 4 scenarios and the speed-vs-price effect-size check.

Every scenario is a 2026 launch simulated in all 8 markets and reported at 36 and 60 months
as fiber penetration, subscribers, revenue AND contribution margin (see simulate.run):
  (a) lower launch price: a permanent -$10 list price, or a 12-month promo
  (b) cable cuts its price $15 six months after fiber launches
  (c) speed tier: 2 Gig at the same price, or 2 Gig for $10 more

Plus, per scenario:
  * payback month: when cumulative margin overtakes baseline for good (paired runs);
  * robust?: whether the 60-month margin verdict (better/worse than baseline) is the same
    at all three price elasticities;
  * scenario a2 at each promo-end re-shop assumption.

`effect_size()` re-runs 2 Gig and -$10 at each price-elasticity and curve band (36 months).

Outputs (data/processed/): scenario_results.csv, scenario_curves.csv, promo_sensitivity.csv,
effect_size_check.csv
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from fibersim.agents import load_tract_seed
from fibersim.config import load_config, with_overrides
from fibersim.data import PROCESSED, load_markets
from fibersim.simulate import monte_carlo

TOTAL = "All 8 markets"
ELASTICITIES = ("low", "base", "high")          # elasticity bands on the BASE curve
HORIZON = 60                                     # longest scenario horizon (payback search)
KEEP = ["month", "run", "subs_fiber", "fiber_passed", "fiber_promo_subs", "fiber_revenue",
        "fiber_revenue_cum", "fiber_margin_cum"]


def scenarios(cfg: dict) -> dict[str, dict]:
    """Scenario name -> config overrides, relative to the configured list price."""
    price = cfg["fiber"]["price"]
    return {
        "baseline": {},
        "a1 -$10 list price": {"fiber": {"price": price - 10}},
        "a2 -$20 promo, 12 mo": {"fiber": {"promo_price": price - 20, "promo_months": 12,
                                           "promo_window_months": 12}},
        "b cable -$15 at month 6": {"competitors": {"cable": {
            "enabled": True, "trigger": "months_after_launch", "months_after_launch": 6,
            "price_cut": 15}}},
        "c1 2 Gig, same price": {"fiber": {"speed_mbps": 2000}},
        "c2 2 Gig, +$10": {"fiber": {"speed_mbps": 2000, "price": price + 10}},
    }


def promo_variants(cfg: dict) -> dict[str, dict]:
    """Scenario a2 at each promo-end re-shop assumption."""
    a2 = scenarios(cfg)["a2 -$20 promo, 12 mo"]
    return {f"a2 promo, {r:.0%} re-shop at end": with_overrides(a2, {"fiber": {"promo_end_reshop": r}})
            for r in cfg["fiber"]["promo_end_reshop_sensitivity"]}


# ---------------------------------------------------------------- simulation
def simulate_markets(cfg: dict, named: dict[str, dict], n_runs: int, months: int,
                     fips_list: list[str] | None = None) -> pd.DataFrame:
    """Monthly per-run results for each scenario in each market (all study markets unless
    `fips_list` is given), plus a TOTAL row (run r uses the same seed in every market, so
    runs can be summed across markets)."""
    cfg = with_overrides(cfg, {"simulation": {"months": months}})
    markets = load_markets()["markets"]
    out = []
    for fips in fips_list or list(markets):
        m = markets[fips]
        seed = load_tract_seed(fips)
        for name, overrides in named.items():
            mc = monte_carlo(seed, with_overrides(cfg, overrides), n_runs)[KEEP]
            out.append(mc.assign(market=m["name"], scenario=name))
    d = pd.concat(out, ignore_index=True)
    tot = (d.groupby(["scenario", "run", "month"], as_index=False)
           [["subs_fiber", "fiber_passed", "fiber_promo_subs", "fiber_revenue",
             "fiber_revenue_cum", "fiber_margin_cum"]].sum())
    d = pd.concat([d, tot.assign(market=TOTAL)], ignore_index=True)
    d["penetration"] = d.subs_fiber / d.fiber_passed
    # month-M run-rate margin: that month's revenue - cost to serve, before its install costs
    d["margin_run_rate"] = d.fiber_revenue - d.subs_fiber * cfg["economics"]["cost_to_serve_monthly"]
    return d


def at_horizons(d: pd.DataFrame, horizons, keys=("market", "scenario")) -> pd.DataFrame:
    """P50 (and P10/P90 for penetration and margin) at each horizon, one row per group."""
    keys = list(keys)
    rows = []
    for h in horizons:
        e = d[d.month == h].groupby(keys, sort=False)
        s = e[["penetration", "subs_fiber", "fiber_revenue_cum", "fiber_margin_cum",
               "margin_run_rate"]].median()
        s.columns = [f"{c}_{h}" for c in ("pen", "subs", "revenue", "margin", "run_rate")]
        s[f"pen_{h}_p10"], s[f"pen_{h}_p90"] = e.penetration.quantile(0.1), e.penetration.quantile(0.9)
        s[f"margin_{h}_p10"] = e.fiber_margin_cum.quantile(0.1)
        s[f"margin_{h}_p90"] = e.fiber_margin_cum.quantile(0.9)
        rows.append(s)
    return pd.concat(rows, axis=1).reset_index()


def vs_baseline(s: pd.DataFrame, keys: list[str], horizons) -> pd.DataFrame:
    """Changes vs the baseline scenario within each group of `keys` (excluding scenario)."""
    vals = [f"{c}_{h}" for h in horizons for c in ("pen", "revenue", "margin", "run_rate")]
    m = s.merge(s.loc[s.scenario == "baseline", keys + vals], on=keys, suffixes=("", "_base"))
    for h in horizons:
        m[f"d_pen_pts_{h}"] = (m[f"pen_{h}"] - m[f"pen_{h}_base"]) * 100
        for c in ("revenue", "margin", "run_rate"):
            m[f"d_{c}_pct_{h}"] = (m[f"{c}_{h}"] / m[f"{c}_{h}_base"] - 1) * 100
    return m.drop(columns=[f"{v}_base" for v in vals])


def payback(d: pd.DataFrame, keys=("market",)) -> pd.DataFrame:
    """When each scenario's cumulative margin overtakes baseline for good.

    Uses the median over runs of the PAIRED gap (same run index = same households and
    draws), so Monte Carlo noise mostly cancels. Returns per (keys, scenario):
      payback_month: first month from which the gap stays >= 0 to the horizon
                     (NaN if the scenario is still behind at the horizon);
      behind_from:   if it ends behind, first month from which it stays behind.
    """
    keys = list(keys)
    base = d[d.scenario == "baseline"][keys + ["run", "month", "fiber_margin_cum"]]
    m = d.merge(base, on=keys + ["run", "month"], suffixes=("", "_base"))
    m["gap"] = m.fiber_margin_cum - m.fiber_margin_cum_base
    gap = m[m.month > 0].groupby(keys + ["scenario", "month"]).gap.median().reset_index()
    rows = []
    for k, g in gap.groupby(keys + ["scenario"], sort=False):
        g = g.sort_values("month")
        ahead = (g.gap >= 0).to_numpy()
        months = g.month.to_numpy()
        # last month where the sign differs from the final sign; the run of equal signs after it
        flips = np.flatnonzero(ahead != ahead[-1])
        first_stable = months[flips[-1] + 1] if len(flips) else months[0]
        rows.append({**dict(zip(keys + ["scenario"], k if isinstance(k, tuple) else (k,))),
                     "payback_month": first_stable if ahead[-1] else np.nan,
                     "behind_from": np.nan if ahead[-1] else first_stable,
                     "gap_final": g.gap.iloc[-1]})
    out = pd.DataFrame(rows)
    out.loc[out.scenario == "baseline", ["payback_month", "behind_from"]] = np.nan
    return out


def payback_label(r) -> str:
    if r.scenario == "baseline":
        return "-"
    if not np.isnan(r.payback_month):
        return "ahead from start" if r.payback_month <= 1 else f"month {int(r.payback_month)}"
    return f"not by {HORIZON}; behind from month {int(r.behind_from)}"



# ---------------------------------------------------------------- Phase 4 scenarios
def run_scenarios(n_runs: int | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Scenario table at BASE elasticity with payback and robustness across elasticities;
    a2 promo sensitivity table."""
    base_cfg = load_config()
    n_runs = n_runs or base_cfg["simulation"]["n_runs"]
    horizons = base_cfg["simulation"]["scenario_months"]
    named = {**scenarios(base_cfg), **promo_variants(base_cfg)}

    tables, curves = [], None
    for el in ELASTICITIES:
        cfg = load_config(elasticity=el)
        d = simulate_markets(cfg, named, n_runs, max(horizons))
        s = vs_baseline(at_horizons(d, horizons), ["market"], horizons)
        s = s.merge(payback(d), on=["market", "scenario"])
        tables.append(s.assign(elasticity=el, elasticity_target=cfg["price_elasticity"][el]))
        if el == "base":
            curves = (d.groupby(["market", "scenario", "month"])
                      [["penetration", "subs_fiber", "fiber_revenue_cum", "fiber_margin_cum"]]
                      .quantile([0.1, 0.5, 0.9]).unstack())
            curves.columns = [f"{c}_p{int(q * 100)}" for c, q in curves.columns]
            curves = curves.reset_index()
    allel = pd.concat(tables, ignore_index=True)
    allel["payback"] = allel.apply(payback_label, axis=1)

    # robust?: same 60-month margin verdict vs baseline at every elasticity
    h = max(horizons)
    allel["beats_base"] = allel[f"d_margin_pct_{h}"] > 0
    verdict = (allel.pivot_table(index=["market", "scenario"], columns="elasticity",
                                 values="beats_base", aggfunc="first")[list(ELASTICITIES)])
    sign = verdict.map(lambda b: "+" if b else "-")
    robust = pd.DataFrame({
        "margin_verdict_by_elasticity": sign.agg("/".join, axis=1),   # low/base/high
        "robust": np.where(verdict.all(axis=1) | (~verdict).all(axis=1), "yes", "no"),
    }).reset_index()
    allel = allel.merge(robust, on=["market", "scenario"])
    allel.loc[allel.scenario == "baseline", ["margin_verdict_by_elasticity", "robust"]] = "-"
    allel.to_csv(PROCESSED / "scenario_results.csv", index=False)
    curves.to_csv(PROCESSED / "scenario_curves.csv", index=False)
    return allel


# ---------------------------------------------------------------- promo roll-off break-even
def breakeven(x: np.ndarray, y: np.ndarray) -> float:
    """First x where y crosses from >= 0 to < 0 (linear interpolation); inf if it never does,
    0 if y starts below 0."""
    if y[0] < 0:
        return 0.0
    for i in range(1, len(x)):
        if y[i] < 0:
            return float(x[i - 1] + (x[i] - x[i - 1]) * y[i - 1] / (y[i - 1] - y[i]))
    return float("inf")


def rolloff_breakeven(n_runs: int = 20) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Sweep direct roll-off churn for scenario a2 and find where it stops beating baseline
    on 60-month margin, at each elasticity. Run twice: with re-shop at the normal monthly
    rate (churn is the only promo-end shock) and with the default elevated re-shop on top."""
    rows = []
    for el in ELASTICITIES:
        cfg = load_config(elasticity=el)
        a2 = scenarios(cfg)["a2 -$20 promo, 12 mo"]
        for reshop_label, reshop in [("normal re-shop", 0.0),
                                     (f"{cfg['fiber']['promo_end_reshop']:.0%} re-shop",
                                      cfg["fiber"]["promo_end_reshop"])]:
            named = {"baseline": {}}
            for c in cfg["fiber"]["promo_rolloff_churn_sweep"]:
                named[f"{c:.2f}"] = with_overrides(a2, {"fiber": {"promo_rolloff_churn": c,
                                                                  "promo_end_reshop": reshop}})
            d = simulate_markets(cfg, named, n_runs, HORIZON)
            s = vs_baseline(at_horizons(d, [HORIZON]), ["market"], [HORIZON])
            s = s.merge(payback(d), on=["market", "scenario"])
            s = s[(s.market == TOTAL) & (s.scenario != "baseline")]
            rows.append(s.assign(churn=s.scenario.astype(float), elasticity=el,
                                 elasticity_target=cfg["price_elasticity"][el], reshop=reshop_label))
    sweep = pd.concat(rows, ignore_index=True)
    be = (sweep.sort_values("churn").groupby(["reshop", "elasticity_target"], sort=False)
          .apply(lambda g: breakeven(g.churn.to_numpy(), g[f"d_margin_pct_{HORIZON}"].to_numpy()),
                 include_groups=False)
          .rename("breakeven_churn").reset_index())
    sweep.to_csv(PROCESSED / "promo_rolloff_sweep.csv", index=False)
    be.to_csv(PROCESSED / "promo_rolloff_breakeven.csv", index=False)
    return sweep, be


# ---------------------------------------------------------------- effect-size check
EFFECT_RUNS = [("base", "base"), ("base", "low"), ("base", "high"), ("low", "base"), ("high", "base")]


def effect_size(n_runs: int = 20) -> pd.DataFrame:
    """2 Gig and -$10 vs baseline at each (curve band, elasticity band), 36 months."""
    rows = []
    for band, elasticity in EFFECT_RUNS:
        cfg = load_config(band=band, elasticity=elasticity)
        named = {"baseline": {}, "2 Gig": {"fiber": {"speed_mbps": 2000}},
                 "-$10/mo": {"fiber": {"price": cfg["fiber"]["price"] - 10}}}
        d = simulate_markets(cfg, named, n_runs, 36)
        s = vs_baseline(at_horizons(d, [36]), ["market"], [36])
        rows.append(s.assign(band=band, elasticity=elasticity,
                             elasticity_target=cfg["price_elasticity"][elasticity]))
    s = pd.concat(rows, ignore_index=True)
    s.to_csv(PROCESSED / "effect_size_check.csv", index=False)
    return s


def scenario_table(allel: pd.DataFrame, market: str = TOTAL) -> pd.DataFrame:
    """Readable table: BASE elasticity, with the robustness verdict."""
    t = allel[(allel.market == market) & (allel.elasticity == "base")].copy()
    out = pd.DataFrame({"scenario": t.scenario})
    for h in (36, 60):
        out[f"pen {h} (%)"] = (t[f"pen_{h}"] * 100).round(1)
        out[f"rev {h} ($M)"] = (t[f"revenue_{h}"] / 1e6).round(1)
        out[f"margin {h} ($M)"] = (t[f"margin_{h}"] / 1e6).round(1)
        out[f"d margin {h}"] = t[f"d_margin_pct_{h}"].round(0).map(lambda x: f"{x:+.0f}%")
    out["payback vs base"] = t.payback
    out["60-mo margin +/- (el. -1.75/-2.5/-3.5)"] = t.margin_verdict_by_elasticity
    out["robust?"] = t.robust
    return out


if __name__ == "__main__":
    pd.set_option("display.width", 250)
    pd.set_option("display.max_columns", 30)
    e = effect_size()
    print("Effect-size check (36 months, all 8 markets):")
    print(e[e.market == TOTAL][["band", "elasticity_target", "scenario", "pen_36", "d_pen_pts_36",
                                "d_revenue_pct_36", "d_margin_pct_36", "d_run_rate_pct_36"]]
          .round(3).to_string(index=False))
    allel = run_scenarios()
    print("\nPhase 4 scenarios (BASE curve, -2.5 elasticity, all 8 markets):")
    print(scenario_table(allel).to_string(index=False))
    sweep, be = rolloff_breakeven()
    print("\nPromo (a2) 60-month margin vs baseline by roll-off churn:")
    print(sweep.pivot_table(index="churn", columns=["reshop", "elasticity_target"],
                            values=f"d_margin_pct_{HORIZON}").round(1).to_string())
    print("\nBreak-even roll-off churn (promo wins unless more than this share leaves):")
    print(be.to_string(index=False))
