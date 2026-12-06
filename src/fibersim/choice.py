"""Multinomial logit choice model.

U_ij = asc_j + beta_price_i * price_j + beta_speed * ln(speed_j)
       + beta_wom * wom_i * [j = fiber] - inertia_i * [j != current_i] + eps_ij,
eps ~ Gumbel  =>  P_ij = exp(V_ij) / sum_k exp(V_ik) over options available to i.
beta_speed is derived from a $ willingness to pay for doubling speed (see speed_coef).
"""
from __future__ import annotations

import numpy as np

from fibersim.config import FIBER, OPTIONS


def price_sensitivity(income: np.ndarray, p: dict) -> np.ndarray:
    """Per-household price coefficient: poorer households are more price-sensitive."""
    return p["beta_price"] * (p["ref_income"] / np.maximum(income, 5_000)) ** p["income_elasticity"]


def speed_coef(p: dict) -> float:
    """Utility per ln(Mbps) such that doubling speed is worth `speed_wtp_per_doubling` $/month
    to a household at ref_income: beta_speed * ln 2 = wtp * |beta_price|."""
    return p["speed_wtp_per_doubling"] * -p["beta_price"] / np.log(2)


def utilities(income, current, tenure, wom, prices, speeds, avail, p: dict) -> np.ndarray:
    """Deterministic utility V (n, 4); unavailable options get -inf.

    income, current, tenure, wom: (n,) arrays; speeds: (4,); avail: (n, 4) bool.
    prices: (4,) for everyone, or (n, 4) when households face different prices (promos).
    """
    asc = np.array([p["asc"][o] for o in OPTIONS])
    v = (asc[None, :]
         + price_sensitivity(income, p)[:, None] * np.atleast_2d(np.asarray(prices, float))
         + speed_coef(p) * np.log(np.asarray(speeds, float))[None, :])
    v[:, FIBER] += p["beta_wom"] * wom
    inertia = p["switching_cost"] + p["tenure_coef"] * np.log1p(tenure / 12)
    not_current = np.ones_like(v, dtype=bool)
    not_current[np.arange(len(current)), current] = False
    v -= inertia[:, None] * not_current
    return np.where(avail, v, -np.inf)


def choice_probabilities(v: np.ndarray) -> np.ndarray:
    """Softmax over available options (numerically stable)."""
    v = v - v.max(1, keepdims=True)
    e = np.exp(v)
    return e / e.sum(1, keepdims=True)


def sample_choices(v: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """Draw choices: argmax(V + Gumbel noise) is an exact draw from the logit probabilities."""
    return np.argmax(v + rng.gumbel(size=v.shape), axis=1)
