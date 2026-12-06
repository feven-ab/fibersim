import numpy as np
import pandas as pd

from fibersim.scenarios import payback, promo_variants, scenarios, vs_baseline


def test_scenario_prices_are_relative_to_list_price(cfg):
    s = scenarios(cfg)
    p = cfg["fiber"]["price"]
    assert s["baseline"] == {}
    assert s["a1 -$10 list price"]["fiber"]["price"] == p - 10
    assert s["c2 2 Gig, +$10"]["fiber"] == {"speed_mbps": 2000, "price": p + 10}


def test_promo_variants_cover_each_reshop_assumption(cfg):
    v = promo_variants(cfg)
    rates = sorted(o["fiber"]["promo_end_reshop"] for o in v.values())
    assert rates == sorted(cfg["fiber"]["promo_end_reshop_sensitivity"])
    assert all(o["fiber"]["promo_months"] == 12 and o["fiber"]["promo_window_months"] == 12
               for o in v.values())


def test_vs_baseline_within_each_market():
    s = pd.DataFrame({"market": ["A", "A", "B", "B"], "scenario": ["baseline", "cut"] * 2,
                      "pen_36": [0.2, 0.3, 0.1, 0.1], "revenue_36": [100, 110, 100, 100],
                      "margin_36": [50, 40, 80, 80], "run_rate_36": [10, 8, 10, 10]})
    d = vs_baseline(s, ["market"], [36]).set_index(["market", "scenario"])
    assert np.isclose(d.loc[("A", "cut"), "d_pen_pts_36"], 10)
    assert np.isclose(d.loc[("A", "cut"), "d_revenue_pct_36"], 10)
    assert np.isclose(d.loc[("A", "cut"), "d_margin_pct_36"], -20)
    assert np.isclose(d.loc[("B", "cut"), "d_margin_pct_36"], 0)


def monthly(scenario, margins):
    return pd.DataFrame({"market": "A", "scenario": scenario, "run": 0,
                         "month": np.arange(len(margins)), "fiber_margin_cum": margins})


def test_payback_month_and_falling_behind():
    base = monthly("baseline", [0, 10, 20, 30, 40, 50])
    d = pd.concat([base,
                   monthly("cut", [0, 5, 12, 28, 41, 60]),       # behind, then ahead from month 4
                   monthly("raise", [0, 15, 25, 31, 39, 45]),    # ahead, then behind from month 4
                   monthly("better", [0, 11, 21, 31, 41, 51])], ignore_index=True)
    p = payback(d).set_index("scenario")
    assert p.loc["cut", "payback_month"] == 4 and np.isnan(p.loc["cut", "behind_from"])
    assert np.isnan(p.loc["raise", "payback_month"]) and p.loc["raise", "behind_from"] == 4
    assert p.loc["better", "payback_month"] == 1
    assert np.isnan(p.loc["baseline", "payback_month"])


def test_breakeven_interpolates_sign_change():
    from fibersim.scenarios import breakeven
    x = np.array([0.0, 0.1, 0.2, 0.3])
    assert np.isclose(breakeven(x, np.array([20.0, 10.0, -10.0, -30.0])), 0.15)
    assert breakeven(x, np.array([5.0, 4.0, 3.0, 2.0])) == float("inf")
    assert breakeven(x, np.array([-1.0, -2.0, -3.0, -4.0])) == 0.0
