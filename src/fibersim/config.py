"""Load config/assumptions.yaml and apply scenario overrides."""
from __future__ import annotations

import copy
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]

# Column order used everywhere for per-option arrays
OPTIONS = ("fiber", "cable", "fwa", "other")
FIBER, CABLE, FWA, OTHER = range(4)


CALIBRATED_PATH = ROOT / "config" / "calibrated_params.yaml"


def load_config(path: Path | None = None, calibrated: bool = True, band: str = "base",
                elasticity: str = "base") -> dict:
    """Assumptions, plus fitted choice parameters if calibration has been run.

    band: penetration-curve band (base/low/high); elasticity: price-elasticity band
    (base/low/high). Only the combinations that were calibrated exist.
    """
    with open(path or ROOT / "config" / "assumptions.yaml") as f:
        cfg = yaml.safe_load(f)
    if calibrated and CALIBRATED_PATH.exists():
        with open(CALIBRATED_PATH) as f:
            fits = yaml.safe_load(f)
        if elasticity not in fits.get(band, {}):
            raise KeyError(f"no calibration for band={band!r}, elasticity={elasticity!r}")
        cfg = with_overrides(cfg, params_to_overrides(fits[band][elasticity]))
    return cfg


def params_to_overrides(theta: dict) -> dict:
    """Map flat fitted parameters (e.g. asc_fiber) onto the nested `choice` config."""
    choice = {k: v for k, v in theta.items() if k not in ("asc_fiber", "elasticity_sim")}
    if "asc_fiber" in theta:
        choice["asc"] = {"fiber": theta["asc_fiber"]}
    return {"choice": choice}


def with_overrides(cfg: dict, overrides: dict | None) -> dict:
    """Deep-merge a nested dict of overrides into a copy of cfg.

    Example: with_overrides(cfg, {"fiber": {"price": 55}, "competitors": {"cable": {"enabled": True}}})
    """
    out = copy.deepcopy(cfg)

    def merge(dst: dict, src: dict) -> None:
        for k, v in src.items():
            if isinstance(v, dict) and isinstance(dst.get(k), dict):
                merge(dst[k], v)
            else:
                dst[k] = v

    merge(out, overrides or {})
    return out
