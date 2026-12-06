import numpy as np
import pandas as pd
import pytest

from fibersim.agents import INCOME_COLS
from fibersim.config import load_config


@pytest.fixture
def cfg():
    return load_config()


@pytest.fixture
def seed_df():
    """Synthetic 3-tract market: full fiber, partial fiber, no fiber/cable."""
    rows = []
    for i, (hh, fib, cab, fwa) in enumerate([(4000, 1.0, 1.0, 1.0), (3000, 0.5, 0.9, 0.5),
                                             (1000, 0.0, 0.0, 0.2)]):
        row = {"tract_geoid": f"t{i}", "households": hh, "fiber_cov_2021": fib,
               "cable_cov_2021": cab, "fwa_cov_2021": fwa}
        row.update({c: 100 for c in INCOME_COLS})
        rows.append(row)
    return pd.DataFrame(rows)


@pytest.fixture
def rng():
    return np.random.default_rng(0)
