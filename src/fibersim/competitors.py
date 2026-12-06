"""Rule-based competitor price responses (cable and 5G FWA).

A rule fires once, either N months after fiber launch or when fiber penetration of
passed households crosses a threshold; the price cut then stays in place.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class CompetitorState:
    triggered_month: dict = field(default_factory=dict)   # provider -> month the cut began


def update_competitors(state: CompetitorState, month: int, fiber_penetration: float,
                       rules: dict) -> dict:
    """Check each rule; return the current $ price cut per provider."""
    cuts = {}
    for provider, rule in rules.items():
        if not rule.get("enabled", False):
            cuts[provider] = 0.0
            continue
        if provider not in state.triggered_month:
            if rule["trigger"] == "months_after_launch":
                fire = month >= rule["months_after_launch"]
            elif rule["trigger"] == "fiber_share":
                fire = fiber_penetration >= rule["fiber_share_threshold"]
            else:
                raise ValueError(f"unknown trigger {rule['trigger']!r} for {provider}")
            if fire:
                state.triggered_month[provider] = month
        cuts[provider] = float(rule["price_cut"]) if provider in state.triggered_month else 0.0
    return cuts
