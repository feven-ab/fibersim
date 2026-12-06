"""Calibrate choice parameters to fiber penetration-by-build-age curves; validate on holdouts.

Design
------
* Each market is simulated from its own estimated fiber build year (Form 477, lead
  provider) for 5 years, so it faces the competition of that era: e.g. a 2016 build sees
  no 5G FWA until 2021, a 2020 build sees FWA ramp up during its first years.
* A few choice parameters (calibration.fit_params) are fit so that the AVERAGE simulated
  curve across TRAINING markets matches the target curve (least squares, Nelder-Mead,
  common random numbers so the objective is smooth).
* beta_price is set in an outer loop so fiber's simulated own-price elasticity matches an
  assumed target (price_elasticity in assumptions.yaml); the curve is re-fit at each step.
  The speed weight follows beta_price (fixed $ willingness to pay, see choice.speed_coef).
* Holdout markets (one per group) are then simulated with the fitted parameters and
  compared with the same curve: MAPE and RMSE per market.

Caveat: no public data reports subscribers by technology per county, so validation tests
whether calibrated household behavior GENERALIZES across markets with different incomes,
competitors and build timing; it is not a test against observed local take rates.
"""
from __future__ import annotations

import time

import numpy as np
import pandas as pd
import yaml
from scipy.optimize import minimize

from fibersim.agents import build_households, load_tract_seed
from fibersim.config import CALIBRATED_PATH, load_config, params_to_overrides, with_overrides
from fibersim.data import PROCESSED, load_markets
from fibersim.simulate import monte_carlo, run

BOUNDS = {"asc_fiber": (-2.0, 2.0), "switching_cost": (0.0, 4.0), "beta_wom": (0.0, 4.0),
          "reeval_rate": (0.01, 0.20)}
GRID_POINTS = {"asc_fiber": 9, "switching_cost": 5, "beta_wom": 5, "reeval_rate": 8}


# ---------------------------------------------------------------- inputs
def market_table() -> pd.DataFrame:
    """Markets with group, holdout flag and estimated build year (lead fiber provider)."""
    b = pd.read_parquet(PROCESSED / "market_build_age.parquet")
    b = b.loc[b.series == "lead_provider", ["county_fips", "est_build_year", "left_censored"]]
    m = pd.DataFrame([{"county_fips": k, **v} for k, v in load_markets()["markets"].items()])
    holdout = set(load_config(calibrated=False)["calibration"]["holdout"])
    m["role"] = np.where(m["county_fips"].isin(holdout), "holdout", "train")
    return m.merge(b, on="county_fips").sort_values(["role", "group", "county_fips"])


def target_curve(cfg: dict, band: str = "base") -> np.ndarray:
    curve = cfg["calibration_targets"]["curves"][band]
    return np.array([curve[y] for y in sorted(curve)], dtype=float)


# ---------------------------------------------------------------- simulation of curves
def apply_params(cfg: dict, theta: dict) -> dict:
    return with_overrides(cfg, params_to_overrides(theta))


def simulate_curve(seed_df: pd.DataFrame, cfg: dict, launch_year: float, n_runs: int,
                   market_idx: int = 0, years: int = 5) -> np.ndarray:
    """(n_runs, years) fiber penetration at months 12, 24, ... from launch_year."""
    cfg = with_overrides(cfg, {"simulation": {"months": 12 * years}})
    out = np.empty((n_runs, years))
    for r in range(n_runs):
        rng = np.random.default_rng([cfg["simulation"]["seed"], market_idx, r])  # common random numbers
        hh = build_households(seed_df, cfg, rng, launch_year)
        df = run(hh, cfg, rng, launch_year)
        out[r] = df["fiber_penetration"].to_numpy()[12::12][:years]
    return out


def mape(sim: np.ndarray, target: np.ndarray) -> float:
    return float(np.mean(np.abs(sim - target) / target) * 100)


def rmse(sim: np.ndarray, target: np.ndarray) -> float:
    return float(np.sqrt(np.mean((sim - target) ** 2)))


# ---------------------------------------------------------------- price elasticity
def price_elasticity(cfg: dict, seeds: list[pd.DataFrame], n_runs: int, dp: float = 5.0) -> float:
    """Arc elasticity of month-36 fiber subscribers for list price +/- dp (2026 launch).

    Subscribers are summed over `seeds` (markets); both prices use the same random
    streams, so the difference isn't swamped by Monte Carlo noise.
    """
    p0 = cfg["fiber"]["price"]
    q = {}
    for sign in (-1, 1):
        c = with_overrides(cfg, {"fiber": {"price": p0 + sign * dp}})
        q[sign] = sum(monte_carlo(s, c, n_runs).query("month == 36").subs_fiber.mean() for s in seeds)
    return float(((q[1] - q[-1]) / ((q[1] + q[-1]) / 2)) / (2 * dp / p0))


# ---------------------------------------------------------------- fit
def fit_curve(cfg: dict, target: np.ndarray, train: list, z_start: np.ndarray | None = None,
              verbose: bool = True) -> tuple[dict, np.ndarray]:
    """Fit calibration.fit_params to the target curve; returns (theta, unit-cube point).

    With z_start (a previous solution) the grid search is skipped: only Nelder-Mead runs.
    """
    names = cfg["calibration"]["fit_params"]
    runs = cfg["calibration"]["runs_per_market"]

    # Optimize in [0, 1] per parameter (scaled by BOUNDS) so one step size suits all.
    lo = np.array([BOUNDS[n][0] for n in names])
    hi = np.array([BOUNDS[n][1] for n in names])

    def unpack(z):
        return {n: float(v) for n, v in zip(names, lo + np.clip(z, 0, 1) * (hi - lo))}

    def objective(z):
        c = apply_params(cfg, unpack(z))
        curves = [simulate_curve(s, c, y, runs, i).mean(0) for i, s, y in train]
        return float(np.sum((np.mean(curves, axis=0) - target) ** 2))

    t = time.perf_counter()
    step = np.array([1 / (GRID_POINTS[n] - 1) for n in names]) / 2
    if z_start is None:
        # 1) Deterministic grid over the unit cube (robust: the simulated objective is bumpy
        #    and optima can sit on a bound, e.g. beta_wom = 0, where Nelder-Mead stalls).
        axes = [np.linspace(0, 1, GRID_POINTS[n]) for n in names]
        grid = np.array(np.meshgrid(*axes, indexing="ij")).reshape(len(names), -1).T
        scores = np.array([objective(z) for z in grid])
        z_best, f_best = grid[scores.argmin()], scores.min()
    else:
        z_best, f_best, step = z_start, objective(z_start), step / 2
    # 2) Local Nelder-Mead refinement from the best point
    res = minimize(objective, z_best, method="Nelder-Mead",
                   options={"xatol": 0.002, "fatol": 1e-7, "maxfev": 150,
                            "initial_simplex": z_best + np.vstack([np.zeros(len(names)),
                                                                   np.diag(step)])})
    if f_best < res.fun:                            # keep the start point if refinement didn't help
        res.x, res.fun = z_best, f_best
    theta = unpack(res.x)
    if verbose:
        print(f"    curve fit {time.perf_counter() - t:.0f}s, SSE={res.fun:.5f}: "
              + ", ".join(f"{k}={v:.3f}" for k, v in theta.items()))
    return theta, np.clip(res.x, 0, 1)


def calibrate(band: str = "base", elasticity: str = "base", verbose: bool = True,
              max_iter: int = 6) -> dict:
    """Fit beta_price (to the elasticity target) and the curve parameters (to `band`)."""
    cfg = load_config(calibrated=False)
    target = target_curve(cfg, band)
    e_target = cfg["price_elasticity"][elasticity]
    tol = cfg["calibration"]["elasticity_tol"]
    train = [(i, load_tract_seed(r.county_fips), r.est_build_year)
             for i, r in enumerate(market_table().itertuples()) if r.role == "train"]
    seeds = [s for _, s, _ in train]

    beta_price, z, history = cfg["choice"]["beta_price"], None, []
    for it in range(max_iter):
        c = with_overrides(cfg, {"choice": {"beta_price": beta_price}})
        theta, z = fit_curve(c, target, train, z, verbose)
        e = price_elasticity(apply_params(c, theta), seeds, cfg["calibration"]["elasticity_runs"])
        history.append((beta_price, e))
        if verbose:
            print(f"  [{band}/{elasticity}] iter {it}: beta_price={beta_price:.4f} -> "
                  f"elasticity {e:.2f} (target {e_target})")
        if abs(e - e_target) < tol:
            break
        # Elasticity rises in magnitude with |beta_price|. Use a secant step on the two points
        # that bracket the target most tightly when its slope has that sign; otherwise (Monte
        # Carlo noise can flip it) scale proportionally from the point closest to the target.
        b1, e1 = min(history, key=lambda h: abs(h[1] - e_target))
        others = [h for h in history if h != (b1, e1)]
        b0, e0 = min(others, key=lambda h: abs(h[1] - e_target)) if others else (b1, e1)
        if b0 != b1 and (e1 - e0) / (b1 - b0) > 0:
            beta_price = b1 + (e_target - e1) * (b1 - b0) / (e1 - e0)
        else:
            beta_price = b1 * e_target / e1
    else:
        print(f"  WARNING [{band}/{elasticity}]: elasticity {e:.2f} not within {tol} of {e_target}")
    return {"beta_price": beta_price, **theta, "elasticity_sim": e}


# ---------------------------------------------------------------- validate
def validate(theta: dict, band: str = "base") -> pd.DataFrame:
    """Per-market P10/P50/P90 curves vs target; MAPE and RMSE on the P50 curve."""
    cfg = load_config(calibrated=False)
    target = target_curve(cfg, band)
    c = apply_params(cfg, theta)
    rows = []
    for i, r in enumerate(market_table().itertuples()):
        sims = simulate_curve(load_tract_seed(r.county_fips), c, r.est_build_year,
                              cfg["calibration"]["validation_runs"], 100 + i)
        p10, p50, p90 = np.percentile(sims, [10, 50, 90], axis=0)
        rows.append({"county_fips": r.county_fips, "market": r.name, "group": r.group,
                     "role": r.role, "build_year": r.est_build_year, "band": band,
                     **{f"y{k + 1}_sim": p50[k] for k in range(len(target))},
                     **{f"y{k + 1}_p10": p10[k] for k in range(len(target))},
                     **{f"y{k + 1}_p90": p90[k] for k in range(len(target))},
                     "mape_pct": mape(p50, target), "rmse_pts": rmse(p50, target) * 100})
    return pd.DataFrame(rows)


# (curve band, elasticity band) pairs to calibrate: every curve band at the base elasticity,
# plus the elasticity sensitivity runs on the base curve.
COMBOS = [("base", "base"), ("low", "base"), ("high", "base"), ("base", "low"), ("base", "high")]


def calibrate_and_validate(combo: tuple[str, str]) -> tuple[str, str, dict, pd.DataFrame]:
    band, elasticity = combo
    t = time.perf_counter()
    theta = calibrate(band, elasticity)
    print(f"[{band}/{elasticity}] done in {time.perf_counter() - t:.0f}s", flush=True)
    return band, elasticity, theta, validate(theta, band).assign(elasticity=elasticity)


def main() -> None:
    from concurrent.futures import ProcessPoolExecutor

    with ProcessPoolExecutor(max_workers=len(COMBOS)) as pool:
        out = list(pool.map(calibrate_and_validate, COMBOS))
    params = {}
    for band, elasticity, theta, _ in out:
        params.setdefault(band, {})[elasticity] = theta
    pd.concat([r for *_, r in out], ignore_index=True).to_csv(
        PROCESSED / "calibration_results.csv", index=False)

    with open(CALIBRATED_PATH, "w") as f:
        f.write("# GENERATED by `python -m fibersim.calibrate` - do not edit by hand.\n"
                "# Choice parameters fit to the penetration curves and price-elasticity targets\n"
                "# in assumptions.yaml, keyed [curve band][elasticity band]. base/base is the\n"
                "# default; the others are sensitivity runs. elasticity_sim is the simulated\n"
                "# elasticity at the fitted values (a check, not a parameter).\n")
        yaml.safe_dump({b: {e: {k: round(v, 4) for k, v in t.items()} for e, t in d.items()}
                        for b, d in params.items()}, f, sort_keys=False)
    print(f"wrote {CALIBRATED_PATH.name} and calibration_results.csv")


if __name__ == "__main__":
    main()
