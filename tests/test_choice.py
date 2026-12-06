import numpy as np
import pytest

from fibersim.choice import (choice_probabilities, price_sensitivity, sample_choices,
                             speed_coef, utilities)
from fibersim.config import CABLE, FIBER, FWA, OTHER

PRICES = np.array([65.0, 75.0, 55.0, 50.0])
SPEEDS = np.array([1000.0, 500.0, 200.0, 25.0])


def v_for(params, n=1, income=75_000, current=CABLE, tenure=0, wom=0.0, prices=PRICES,
          avail=None):
    avail = np.ones((n, 4), bool) if avail is None else avail
    return utilities(np.full(n, float(income)), np.full(n, current), np.full(n, tenure),
                     np.full(n, wom), prices, SPEEDS, avail, params)


def test_probabilities_sum_to_one_and_respect_availability(cfg):
    avail = np.array([[True, True, True, True], [False, True, False, True]])
    p = choice_probabilities(v_for(cfg["choice"], n=2, avail=avail))
    assert np.allclose(p.sum(1), 1)
    assert p[1, FIBER] == 0 and p[1, FWA] == 0


def test_lower_fiber_price_raises_fiber_probability(cfg):
    cheap = PRICES.copy(); cheap[FIBER] = 45
    p_base = choice_probabilities(v_for(cfg["choice"]))[0, FIBER]
    p_cheap = choice_probabilities(v_for(cfg["choice"], prices=cheap))[0, FIBER]
    assert p_cheap > p_base


def test_lower_income_is_more_price_sensitive(cfg):
    b = price_sensitivity(np.array([30_000.0, 150_000.0]), cfg["choice"])
    assert b[0] < b[1] < 0


def test_switching_cost_keeps_customers(cfg):
    low = {**cfg["choice"], "switching_cost": 0.0}
    high = {**cfg["choice"], "switching_cost": 3.0}
    stay_low = choice_probabilities(v_for(low))[0, CABLE]
    stay_high = choice_probabilities(v_for(high))[0, CABLE]
    assert stay_high > stay_low


def test_word_of_mouth_raises_fiber_probability(cfg):
    p0 = choice_probabilities(v_for(cfg["choice"], wom=0.0))[0, FIBER]
    p1 = choice_probabilities(v_for(cfg["choice"], wom=0.6))[0, FIBER]
    assert p1 > p0


def test_sampled_choices_match_logit_probabilities(cfg):
    n = 200_000
    v = v_for(cfg["choice"], n=n)
    draws = sample_choices(v, np.random.default_rng(1))
    freq = np.bincount(draws, minlength=4) / n
    assert np.allclose(freq, choice_probabilities(v[:1])[0], atol=0.005)


def test_never_samples_unavailable_option(cfg):
    avail = np.zeros((5000, 4), bool); avail[:, OTHER] = True; avail[:, CABLE] = True
    draws = sample_choices(v_for(cfg["choice"], n=5000, avail=avail), np.random.default_rng(2))
    assert set(np.unique(draws)) <= {CABLE, OTHER}


@pytest.mark.parametrize("current", [FIBER, CABLE, FWA, OTHER])
def test_inertia_applies_to_every_option_except_current(cfg, current):
    p = {**cfg["choice"], "switching_cost": 1.0, "tenure_coef": 0.0}
    no_sc = {**p, "switching_cost": 0.0}
    diff = v_for(no_sc, current=current) - v_for(p, current=current)
    expected = np.ones(4); expected[current] = 0
    assert np.allclose(diff[0], expected)


@pytest.mark.parametrize("beta_price", [-0.03, -0.05, -0.08])
def test_speed_weight_keeps_wtp_when_price_weight_changes(cfg, beta_price):
    p = {**cfg["choice"], "beta_price": beta_price}
    faster = SPEEDS.copy(); faster[FIBER] *= 2
    pricier = PRICES.copy(); pricier[FIBER] += p["speed_wtp_per_doubling"]
    v = utilities(np.array([float(p["ref_income"])]), np.array([CABLE]), np.array([0]),
                  np.array([0.0]), pricier, faster, np.ones((1, 4), bool), p)
    # doubling speed and charging the WTP for it leaves a ref-income household indifferent
    assert np.isclose(v[0, FIBER], v_for(p)[0, FIBER])
    assert speed_coef(p) > 0
