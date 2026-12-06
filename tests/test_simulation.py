import numpy as np

from fibersim.agents import INCOME_EDGES, build_households, fwa_share_at
from fibersim.competitors import CompetitorState, update_competitors
from fibersim.config import FIBER, OPTIONS, with_overrides
from fibersim.simulate import PromoBook, monte_carlo, run, step

PRICES = np.array([65.0, 75.0, 55.0, 50.0])
SPEEDS = np.array([1000.0, 500.0, 200.0, 25.0])


# ---------------------------------------------------------------- agents
def test_agent_count_follows_scale(cfg, seed_df, rng):
    hh = build_households(seed_df, cfg, rng)
    assert hh.n == seed_df["households"].sum() // cfg["simulation"]["agent_scale"]


def test_incomes_within_acs_bracket_range(cfg, seed_df, rng):
    hh = build_households(seed_df, cfg, rng)
    assert hh.income.min() >= INCOME_EDGES[0] and hh.income.max() <= INCOME_EDGES[-1]


def test_initial_providers_are_available_and_not_fiber(cfg, seed_df, rng):
    hh = build_households(seed_df, cfg, rng)
    avail = hh.availability(fwa_share_at(cfg["simulation"]["launch_year"],
                                         cfg["fwa"]["availability_ramp"]))
    assert (hh.provider != FIBER).all()
    assert avail[np.arange(hh.n), hh.provider].all()


def test_no_fiber_or_cable_in_unserved_tract(cfg, seed_df, rng):
    hh = build_households(seed_df, cfg, rng)
    unserved = hh.tract == 2
    assert not hh.fiber_avail[unserved].any() and not hh.cable_avail[unserved].any()


def test_fwa_availability_grows_and_is_capped_by_form477(cfg, seed_df, rng):
    hh = build_households(seed_df, cfg, rng)
    a_low, a_high = hh.fwa_available(0.2), hh.fwa_available(0.9)
    assert (a_high | ~a_low).all()                     # anyone with FWA at 20% keeps it at 90%
    capped = hh.tract == 2                              # Form 477 says 20% coverage there
    assert a_high[capped].mean() < 0.3


def test_fwa_ramp_interpolates(cfg):
    ramp = {2021: 0.1, 2022: 0.3}
    assert fwa_share_at(2021.5, ramp) == 0.2 and fwa_share_at(2030, ramp) == 0.3


# ---------------------------------------------------------------- one step
def test_step_with_no_reevaluation_changes_nothing(cfg, seed_df, rng):
    hh = build_households(seed_df, cfg, rng)
    before = hh.provider.copy()
    params = {**cfg["choice"], "reeval_rate": 0.0}
    assert step(hh, PRICES, SPEEDS, hh.availability(0.5), params, cfg, rng) == 0
    assert (hh.provider == before).all()


def test_contract_locked_households_never_switch(cfg, seed_df, rng):
    hh = build_households(seed_df, cfg, rng)
    hh.contract_left[:] = 5
    before = hh.provider.copy()
    params = {**cfg["choice"], "reeval_rate": 1.0, "switching_cost": 0.0}
    step(hh, PRICES, SPEEDS, hh.availability(0.5), params, cfg, rng)
    assert (hh.provider == before).all()
    assert (hh.contract_left == 4).all()


def test_step_only_picks_available_options_and_conserves_agents(cfg, seed_df, rng):
    hh = build_households(seed_df, cfg, rng)
    n = hh.n
    params = {**cfg["choice"], "reeval_rate": 1.0, "switching_cost": 0.0}
    avail = hh.availability(0.5)
    step(hh, PRICES, SPEEDS, avail, params, cfg, rng)
    assert hh.n == n
    assert avail[np.arange(n), hh.provider].all()
    assert (hh.provider == FIBER).any()                 # fiber gets adopted when it's attractive


def test_switchers_reset_tenure(cfg, seed_df, rng):
    hh = build_households(seed_df, cfg, rng)
    before, tenure_before = hh.provider.copy(), hh.tenure.copy()
    params = {**cfg["choice"], "reeval_rate": 1.0, "switching_cost": 0.0}
    step(hh, PRICES, SPEEDS, hh.availability(0.5), params, cfg, rng)
    moved = hh.provider != before
    assert moved.any() and (hh.tenure[moved] == 0).all()
    assert (hh.tenure[~moved] == tenure_before[~moved] + 1).all()


# ---------------------------------------------------------------- competitors & pricing
def test_cable_cut_fires_after_n_months():
    rules = {"cable": {"enabled": True, "trigger": "months_after_launch",
                       "months_after_launch": 6, "price_cut": 15}}
    s = CompetitorState()
    assert update_competitors(s, 5, 0.0, rules)["cable"] == 0
    assert update_competitors(s, 6, 0.0, rules)["cable"] == 15
    assert update_competitors(s, 7, 0.0, rules)["cable"] == 15     # stays in place


def test_fiber_share_trigger_and_disabled_rule():
    rules = {"fwa": {"enabled": True, "trigger": "fiber_share", "fiber_share_threshold": 0.2,
                     "price_cut": 5},
             "cable": {"enabled": False, "trigger": "months_after_launch",
                       "months_after_launch": 0, "price_cut": 15}}
    s = CompetitorState()
    assert update_competitors(s, 10, 0.19, rules) == {"fwa": 0.0, "cable": 0.0}
    assert update_competitors(s, 11, 0.21, rules) == {"fwa": 5.0, "cable": 0.0}


def test_run_accounting_and_reproducibility(cfg, seed_df):
    def one():
        r = np.random.default_rng(7)
        return run(build_households(seed_df, cfg, r), cfg, r)

    a, b = one(), one()
    assert a.equals(b)
    subs = a[[f"subs_{o}" for o in OPTIONS]].sum(axis=1)
    assert (subs == a["households"]).all()
    assert a["fiber_penetration"].between(0, 1).all()
    assert a.loc[0, "subs_fiber"] == 0 and a["subs_fiber"].iloc[-1] > 0
    assert len(a) == cfg["simulation"]["months"] + 1


def test_cable_price_cut_lowers_fiber_adoption(cfg, seed_df):
    base = monte_carlo(seed_df, cfg, n_runs=8)
    cut = monte_carlo(seed_df, with_overrides(cfg, {"competitors": {"cable": {"enabled": True}}}),
                      n_runs=8)
    assert cut.query("month == 36").subs_fiber.mean() < base.query("month == 36").subs_fiber.mean()


def test_margin_is_revenue_less_serving_and_install_costs(cfg, seed_df):
    r = np.random.default_rng(3)
    a = run(build_households(seed_df, cfg, r), cfg, r)
    e = cfg["economics"]
    expected = (a.fiber_revenue - e["cost_to_serve_monthly"] * a.subs_fiber
                - e["install_cost"] * a.fiber_gross_adds)
    assert np.allclose(a.fiber_margin, expected)
    assert np.isclose(a.fiber_margin_cum.iloc[-1], a.fiber_margin.sum())
    # net change in subscribers = gross adds - losses, so gross adds are never below it
    assert (a.fiber_gross_adds.iloc[1:] >= a.subs_fiber.diff().iloc[1:]).all()
    assert a.loc[0, "fiber_gross_adds"] == 0


# ---------------------------------------------------------------- per-customer promo
PROMO = {"fiber": {"promo_price": 45, "promo_months": 12, "promo_window_months": 12}}


def test_promo_book_prices_each_customer_from_their_own_join_month():
    b = PromoBook(price=45, window=2, length=3, left=np.zeros(3, int), had=np.zeros(3, bool),
                  done=np.zeros(3, bool))
    off = np.zeros(3, bool)
    assert (b.fiber_prices(off, 1, 65) == 45).all()            # offered during the window
    joined1 = np.array([True, False, False])
    b.update(off, joined1, month=1)                             # household 0 joins in month 1
    joined2 = np.array([True, True, False])
    b.update(joined1, joined2, month=2)                         # household 1 joins in month 2
    assert (b.fiber_prices(joined2, 3, 65) == [45, 45, 65]).all()   # 2 can't join at promo now
    paid = [b.update(joined2, joined2, m).copy() for m in (3, 4)]
    assert paid[0].tolist() == [True, True, False]              # month 3: 0's 3rd, 1's 2nd month
    assert paid[1].tolist() == [False, True, False]             # month 4: 0 has rolled off
    assert b.rolling_off(joined2).tolist() == [True, True, False]


def test_promo_revenue_and_rolloffs_follow_each_customer(cfg, seed_df):
    c = with_overrides(cfg, PROMO)
    r = np.random.default_rng(5)
    a = run(build_households(seed_df, c, r), c, r)
    list_p = c["fiber"]["price"]
    assert np.allclose(a.fiber_revenue, 45 * a.fiber_promo_subs
                       + list_p * (a.subs_fiber - a.fiber_promo_subs))
    assert (a.fiber_promo_subs <= a.subs_fiber).all()
    assert a.loc[a.month > 12, "fiber_promo_adds"].sum() == 0          # window closes at 12
    assert a.loc[a.month <= 12, "fiber_rolloffs"].sum() == 0           # earliest roll-off: 13
    assert a.loc[a.month > 24, "fiber_promo_subs"].sum() == 0          # last joiners done by 24
    assert a.loc[a.month.between(13, 24), "fiber_rolloffs"].sum() > 0  # staggered roll-offs


def test_no_promo_when_window_is_zero(cfg, seed_df):
    off = with_overrides(cfg, {"fiber": {"promo_price": 45, "promo_window_months": 0}})
    assert monte_carlo(seed_df, cfg, n_runs=2).equals(monte_carlo(seed_df, off, n_runs=2))


def test_promo_end_triggers_price_shock_reshop(cfg, seed_df):
    def subs(reshop):
        c = with_overrides(cfg, PROMO)
        c = with_overrides(c, {"fiber": {"promo_end_reshop": reshop}})
        return monte_carlo(seed_df, c, n_runs=4).groupby("month").subs_fiber.mean()

    calm, shock = subs(0.0), subs(1.0)
    assert calm.loc[:12].equals(shock.loc[:12])          # identical until the first roll-off
    assert shock.loc[24] < calm.loc[24]                  # roll-off re-shoppers face $65 list


def test_full_rolloff_churn_removes_every_rolling_subscriber(cfg, seed_df):
    c = with_overrides(cfg, {"fiber": {**PROMO["fiber"], "promo_rolloff_churn": 1.0}})
    r = np.random.default_rng(11)
    a = run(build_households(seed_df, c, r), c, r)
    assert a.fiber_rolloffs.sum() > 0
    assert (a.fiber_rolloff_churned == a.fiber_rolloffs).all()


def test_zero_rolloff_churn_changes_nothing(cfg, seed_df):
    a = monte_carlo(seed_df, with_overrides(cfg, PROMO), n_runs=3)
    b = monte_carlo(seed_df, with_overrides(cfg, {"fiber": {**PROMO["fiber"],
                                                            "promo_rolloff_churn": 0.0}}), n_runs=3)
    assert a.equals(b)
