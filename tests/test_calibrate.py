import numpy as np

from fibersim.calibrate import mape, rmse, target_curve
from fibersim.config import load_config, params_to_overrides, with_overrides


def test_error_metrics():
    t = np.array([0.10, 0.20])
    assert np.isclose(mape(np.array([0.11, 0.18]), t), 10.0)
    assert np.isclose(rmse(t + 0.01, t), 0.01)


def test_target_bands_are_ordered(cfg):
    low, base, high = (target_curve(cfg, b) for b in ("low", "base", "high"))
    assert (low < base).all() and (base < high).all()
    assert (np.diff(base) > 0).all()


def test_fitted_params_map_into_choice_config(cfg):
    c = with_overrides(cfg, params_to_overrides({"asc_fiber": 0.7, "reeval_rate": 0.1}))
    assert c["choice"]["asc"]["fiber"] == 0.7 and c["choice"]["reeval_rate"] == 0.1
    assert c["choice"]["asc"]["cable"] == cfg["choice"]["asc"]["cable"]   # untouched


def test_uncalibrated_config_ignores_fitted_params():
    raw = load_config(calibrated=False)
    assert raw["choice"]["reeval_rate"] == 0.04
