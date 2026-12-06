"""FiberSim scenario tool.

Pick a market, set the fiber offer and competitor response, and compare against the
calibrated baseline: penetration with a P10-P90 band, contribution margin, and payback.

Run:  streamlit run app/streamlit_app.py
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fibersim.config import load_config, with_overrides  # noqa: E402
from fibersim.config import ROOT  # noqa: E402
from fibersim.data import PROCESSED, load_markets  # noqa: E402
from fibersim.scenarios import TOTAL, payback, scenarios, simulate_markets  # noqa: E402

st.set_page_config(page_title="FiberSim", layout="wide")

# Categorical slots 1-2 of the reference palette (validated adjacent pair, light & dark).
COLORS = {"Baseline": "#2a78d6", "Scenario": "#eb6834"}
BAND_ALPHA = 0.18        # Monte Carlo P10-P90 band
RANGE_ALPHA = 0.07       # calibration-range band: lighter, drawn underneath

# (curve band, elasticity band) combinations that were calibrated
CALIBRATIONS = {
    "BASE curve, elasticity -2.5 (default)": ("base", "base"),
    "BASE curve, elasticity -1.75 (less price-sensitive)": ("base", "low"),
    "BASE curve, elasticity -3.5 (more price-sensitive)": ("base", "high"),
    "LOW penetration curve, elasticity -2.5": ("low", "base"),
    "HIGH penetration curve, elasticity -2.5": ("high", "base"),
}
PRESET_LABELS = {
    "baseline": "Custom (start from baseline)",
    "a1 -$10 list price": "(a1) -$10 list price",
    "a2 -$20 promo, 12 mo": "(a2) $45 for each customer's first 12 months",
    "b cable -$15 at month 6": "(b) Cable cuts $15 at month 6",
    "c1 2 Gig, same price": "(c1) 2 Gig, same price",
    "c2 2 Gig, +$10": "(c2) 2 Gig at +$10",
}


# Pre-computed views (the presets at default settings) load from data/processed/app_cache/
# instead of re-simulating, so the opening view is instant. Files are keyed by the request
# AND a fingerprint of the model code and config, so any model change invalidates them.
# Regenerate with `python app/precompute.py`.
CACHE_DIR = PROCESSED / "app_cache"
CACHE_COLS = ["scenario", "run", "month", "penetration", "subs_fiber", "fiber_revenue_cum",
              "fiber_margin_cum"]


def model_fingerprint() -> str:
    h = hashlib.sha1()
    for f in sorted((ROOT / "src" / "fibersim").glob("*.py")) + sorted((ROOT / "config").glob("*.yaml")):
        h.update(f.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()[:12]


@st.cache_data(show_spinner=False)
def simulate(calibration: tuple[str, str], scenario_json: str, econ_json: str,
             fips: tuple[str, ...], n_runs: int, months: int) -> pd.DataFrame:
    """Baseline and scenario, per run and month, summed over the chosen markets.
    Economics apply to both, so margins stay comparable."""
    key = json.dumps([model_fingerprint(), calibration, json.loads(scenario_json),
                      json.loads(econ_json), sorted(fips), n_runs, months], sort_keys=True)
    path = CACHE_DIR / f"{hashlib.sha1(key.encode()).hexdigest()[:16]}.parquet"
    if path.exists():
        return pd.read_parquet(path)
    band, elasticity = calibration
    cfg = with_overrides(load_config(band=band, elasticity=elasticity), json.loads(econ_json))
    named = {"Baseline": {}, "Scenario": json.loads(scenario_json)}
    d = simulate_markets(cfg, named, n_runs, months, list(fips))
    d = d.loc[d.market == TOTAL, CACHE_COLS].reset_index(drop=True)
    if os.environ.get("FIBERSIM_WRITE_CACHE"):
        CACHE_DIR.mkdir(exist_ok=True)
        d.to_parquet(path, index=False)
    return d


def band_trace(df: pd.DataFrame, col: str, name: str, scale: float = 1.0) -> list[go.Scatter]:
    """P10-P90 band + P50 line for one scenario."""
    q = df.groupby("month")[col].quantile([0.1, 0.5, 0.9]).unstack() * scale
    color = COLORS[name]
    r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
    return [
        go.Scatter(x=list(q.index) + list(q.index[::-1]),
                   y=list(q[0.9]) + list(q[0.1][::-1]), fill="toself",
                   fillcolor=f"rgba({r},{g},{b},{BAND_ALPHA})", line=dict(width=0),
                   hoverinfo="skip", showlegend=False, name=f"{name} P10-P90"),
        go.Scatter(x=q.index, y=q[0.5], name=name, mode="lines",
                   line=dict(color=color, width=2),
                   customdata=np.stack([q[0.1], q[0.9]], axis=1),
                   hovertemplate=f"{name}: %{{y:.1f}} (P10 %{{customdata[0]:.1f}}, "
                                 f"P90 %{{customdata[1]:.1f}})<extra></extra>"),
    ]


def range_trace(lo: pd.Series, hi: pd.Series, name: str, label: str) -> list[go.Scatter]:
    """Parameter-uncertainty band between two medians (LOW and HIGH calibrations): lighter
    than the Monte Carlo band, with dotted edges and its own legend entry."""
    color = COLORS[name]
    r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
    top, bottom = np.maximum(lo, hi), np.minimum(lo, hi)
    edge = dict(color=f"rgba({r},{g},{b},0.55)", width=1, dash="dot")
    return [
        go.Scatter(x=list(top.index) + list(bottom.index[::-1]),
                   y=list(top) + list(bottom[::-1]), fill="toself",
                   fillcolor=f"rgba({r},{g},{b},{RANGE_ALPHA})", line=dict(width=0),
                   name=label, hoverinfo="skip", legendgroup=label),
        go.Scatter(x=top.index, y=top, mode="lines", line=edge, showlegend=False,
                   legendgroup=label, hovertemplate=f"{label}, upper: %{{y:.1f}}<extra></extra>"),
        go.Scatter(x=bottom.index, y=bottom, mode="lines", line=edge, showlegend=False,
                   legendgroup=label, hovertemplate=f"{label}, lower: %{{y:.1f}}<extra></extra>"),
    ]


def median_gap(df: pd.DataFrame) -> pd.Series:
    """Median over runs of the paired cumulative-margin gap, scenario minus baseline ($M)."""
    w = df.pivot_table(index=["run", "month"], columns="scenario", values="fiber_margin_cum")
    return ((w.Scenario - w.Baseline) / 1e6).groupby("month").median()


def style(fig: go.Figure, y_title: str, y_suffix: str = "", y_prefix: str = "") -> go.Figure:
    fig.update_layout(
        height=360, margin=dict(l=10, r=10, t=10, b=10), hovermode="x unified",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0),
        xaxis=dict(title="Months since fiber launch", showgrid=False, zeroline=False),
        yaxis=dict(title=y_title, ticksuffix=y_suffix, tickprefix=y_prefix, zeroline=False))
    return fig


# ---------------------------------------------------------------- sidebar: setup
markets = load_markets()["markets"]
names = {m["name"]: f for f, m in markets.items()}

st.sidebar.header("Market & model")
market = st.sidebar.selectbox("Market", ["All 8 markets"] + sorted(names), index=0)
fips = tuple(markets) if market == "All 8 markets" else (names[market],)
# Defaults (BASE curve, -2.5, 60 months, 40 runs) match the README and docs exactly.
calibration = CALIBRATIONS[st.sidebar.selectbox("Calibration", list(CALIBRATIONS), index=0)]
months = st.sidebar.radio("Horizon (months)", [36, 60], index=1, horizontal=True)
n_runs = st.sidebar.slider("Monte Carlo runs", 10, 40, 40, step=5,
                           help="40 matches the published results. Presets at default settings "
                                "load instantly; other settings re-simulate (all 8 markets at "
                                "40 runs takes ~10-30 s).")
show_range = st.sidebar.toggle(
    "Show calibration range (LOW-HIGH curves)", value=st.query_params.get("range") == "1",
    help="Adds a lighter band: the same scenario simulated with the LOW and HIGH penetration-"
         "curve calibrations (elasticity -2.5). It shows parameter uncertainty, which the Monte "
         "Carlo P10-P90 band does not. Triples the simulation time for non-preset settings.")

cfg = load_config(band=calibration[0], elasticity=calibration[1])
presets = scenarios(cfg)
elasticity = cfg["price_elasticity"]
cable_price = cfg["cable"]["price"]

# Break-even roll-off churn for the default promo at the selected elasticity (BASE curve),
# from `python -m fibersim.scenarios`: [roll-off churn only, with the elevated re-shop too]
be = pd.read_csv(PROCESSED / "promo_rolloff_breakeven.csv")
be = be[np.isclose(be.elasticity_target, elasticity[calibration[1]])].breakeven_churn
be_text = f"{be.min() * 100:.0f}-{be.max() * 100:.0f}%"

# ---------------------------------------------------------------- sidebar: scenario
st.sidebar.header("Scenario")
# Opens on the 12-month promo (a2), the headline finding. ?preset=a1 / b / c1 / c2 / baseline
# in the URL opens another preset, so a view can be linked.
preset_ids = {key.split()[0]: key for key in PRESET_LABELS}
start = preset_ids.get(st.query_params.get("preset", "a2"), "a2 -$20 promo, 12 mo")
preset_key = st.sidebar.selectbox("Start from", list(PRESET_LABELS), format_func=PRESET_LABELS.get,
                                  index=list(PRESET_LABELS).index(start))
p = with_overrides(cfg, presets[preset_key])      # preset values seed the controls below
k = f"{preset_key}-"                               # new widget keys per preset -> controls reset

st.sidebar.subheader("Fiber offer")
price = st.sidebar.slider("List price ($/month)", 40, 95, int(p["fiber"]["price"]), key=k + "price")
speed = st.sidebar.select_slider("Speed tier (Mbps)", [500, 1000, 2000, 5000],
                                 value=int(p["fiber"]["speed_mbps"]), key=k + "speed")
promo_on = st.sidebar.toggle("Launch promo", value=p["fiber"]["promo_price"] is not None,
                             key=k + "promo")
promo = {"promo_price": None, "promo_window_months": 0}
if promo_on:
    promo["promo_price"] = st.sidebar.slider(
        "Promo price ($/month)", 20, price, min(price, int(p["fiber"]["promo_price"] or price - 20)),
        key=k + "pprice")
    promo["promo_months"] = st.sidebar.slider(
        "Promo length per customer (months)", 1, 24, int(p["fiber"]["promo_months"] or 12),
        key=k + "pm", help="Each customer pays the promo price for this many months from the "
                           "month they join, then rolls off to the list price.")
    promo["promo_window_months"] = st.sidebar.slider(
        "Eligible: joins within N months of launch", 1, 36,
        int(p["fiber"]["promo_window_months"] or 12), key=k + "pw",
        help="Who gets the promo: households that join fiber in months 1..N after launch.")
    promo["promo_end_reshop"] = st.sidebar.select_slider(
        "Promo-end re-shop (assumption)", [0.15, 0.30, 0.50],
        value=cfg["fiber"]["promo_end_reshop"], format_func=lambda r: f"{r:.0%}", key=k + "rs",
        help="Share of promo subscribers who re-shop the month the promo ends. They still "
             "face the usual switching cost, so at the default prices only about 1 in 5 of "
             "them leave.")
    promo["promo_rolloff_churn"] = st.sidebar.slider(
        "Roll-off churn: promo subscribers who leave at promo end", 0, 50,
        int(cfg["fiber"]["promo_rolloff_churn"] * 100), step=5, format="%d%%", key=k + "churn",
        help=f"Leave outright when the promo ends, whatever the switching cost. At elasticity "
             f"{elasticity[calibration[1]]}, the default ${cfg['fiber']['price'] - 20:.0f} "
             f"promo (12 months per customer, 12-month window) stops beating baseline on 60-month margin at about {be_text} "
             f"(BASE curve, all 8 markets).") / 100


def competitor_controls(name: str, label: str) -> dict:
    rule = p["competitors"][name]
    on = st.sidebar.toggle(f"{label} cuts price", value=rule["enabled"], key=k + name)
    if not on:
        return {"enabled": False}
    trig = st.sidebar.radio(f"{label} trigger", ["months_after_launch", "fiber_share"],
                            index=["months_after_launch", "fiber_share"].index(rule["trigger"]),
                            format_func={"months_after_launch": "Months after launch",
                                         "fiber_share": "Fiber penetration reaches"}.get,
                            horizontal=True, key=k + name + "t")
    out = {"enabled": True, "trigger": trig}
    if trig == "months_after_launch":
        out["months_after_launch"] = st.sidebar.slider(f"{label}: months after launch", 0, 36,
                                                       int(rule["months_after_launch"]),
                                                       key=k + name + "m")
    else:
        out["fiber_share_threshold"] = st.sidebar.slider(
            f"{label}: fiber penetration threshold", 0.05, 0.50,
            float(rule["fiber_share_threshold"]), 0.05, format="%.2f", key=k + name + "s")
    out["price_cut"] = st.sidebar.slider(f"{label}: price cut ($/month)", 0, 30,
                                         int(rule["price_cut"]), key=k + name + "c")
    return out


st.sidebar.subheader("Competitor response")
comp = {"cable": competitor_controls("cable", "Cable"), "fwa": competitor_controls("fwa", "5G FWA")}

st.sidebar.subheader("Economics (assumptions)")
cts = st.sidebar.number_input("Cost to serve ($/sub/month)", 0, 60,
                              int(cfg["economics"]["cost_to_serve_monthly"]), key="cts")
install = st.sidebar.number_input("Install + acquisition ($/gross add)", 0, 2000,
                                  int(cfg["economics"]["install_cost"]), step=50, key="inst")

scenario = {"fiber": {"price": price, "speed_mbps": speed, **promo}, "competitors": comp}
econ = {"economics": {"cost_to_serve_monthly": cts, "install_cost": install}}

# ---------------------------------------------------------------- run
st.title("FiberSim: fiber launch scenarios")
with st.container(border=True):
    st.markdown("""
**Key findings** (all 8 markets, base calibration, 60-month contribution margin vs a \\$65 launch)
- **A \\$45 promo (each customer's first 12 months) beats a permanent price cut:** +27%
  margin, pays back in month 29, and wins at every price sensitivity tested, unless more than
  ~28-31% of promo customers leave when their promo ends.
- **A permanent -\\$10 cut buys share, not profit:** +12 pts penetration, but only breaks even
  on margin by month 60.
- **2 Gig at the same price:** +18% margin, if it costs no more to serve.
- **A \\$15 cable price cut at month 6 is the biggest risk:** -6 pts penetration and -29% margin.
""")
st.caption(f"{market} · fiber launch in {int(cfg['simulation']['launch_year'])} · "
           f"{n_runs} Monte Carlo runs · baseline = ${cfg['fiber']['price']:.0f}, "
           f"{cfg['fiber']['speed_mbps']:,} Mbps, no promo, no competitor response")

with st.spinner("Simulating..."):
    d = simulate(calibration, json.dumps(scenario), json.dumps(econ), fips, n_runs, months)
    # parameter uncertainty: the same request under the LOW and HIGH curve calibrations
    ranges = ({c: simulate((c, "base"), json.dumps(scenario), json.dumps(econ), fips, n_runs,
                           months) for c in ("low", "high")} if show_range else {})

end = d[d.month == months].groupby("scenario")
med = end[["penetration", "subs_fiber", "fiber_revenue_cum", "fiber_margin_cum"]].median()
pb = payback(d.assign(market=market,
                      scenario=d.scenario.replace({"Baseline": "baseline"}))).set_index("scenario")
pb_row = pb.loc["Scenario"]

# ---------------------------------------------------------------- KPI row
same = (d[d.scenario == "Scenario"].fiber_margin_cum.to_numpy()
        == d[d.scenario == "Baseline"].fiber_margin_cum.to_numpy()).all()
b, s = med.loc["Baseline"], med.loc["Scenario"]
c = st.columns(5)


def delta(text: str) -> str | None:
    return None if same else text


c[0].metric(f"Penetration, month {months}", f"{s.penetration:.1%}",
            delta(f"{(s.penetration - b.penetration) * 100:+.1f} pts vs baseline"))
c[1].metric("Fiber subscribers", f"{s.subs_fiber:,.0f}", delta(f"{s.subs_fiber - b.subs_fiber:+,.0f}"))
c[2].metric(f"Revenue, {months} mo", f"${s.fiber_revenue_cum / 1e6:,.1f}M",
            delta(f"{s.fiber_revenue_cum / b.fiber_revenue_cum - 1:+.0%}"))
c[3].metric(f"Contribution margin, {months} mo", f"${s.fiber_margin_cum / 1e6:,.1f}M",
            delta(f"{s.fiber_margin_cum / b.fiber_margin_cum - 1:+.0%}"))
if same:
    pb_text, pb_help = "-", "Scenario is identical to baseline."
elif not np.isnan(pb_row.payback_month):
    pb_text = "Ahead from start" if pb_row.payback_month <= 1 else f"Month {int(pb_row.payback_month)}"
    pb_help = "First month from which cumulative margin stays at or above baseline."
else:
    pb_text = f"Not by {months}"
    pb_help = f"Behind baseline on cumulative margin from month {int(pb_row.behind_from)}."
c[4].metric("Margin payback vs baseline", pb_text, help=pb_help)

# ---------------------------------------------------------------- charts
left, right = st.columns(2)
with left:
    st.subheader("Fiber penetration of households passed")
    fig = go.Figure()
    for name in ("Baseline", "Scenario"):
        if ranges:
            lo, hi = (ranges[c][ranges[c].scenario == name].groupby("month").penetration.median()
                      * 100 for c in ("low", "high"))
            fig.add_traces(range_trace(lo, hi, name, f"{name}: calibration range (LOW-HIGH curves)"))
        fig.add_traces(band_trace(d[d.scenario == name], "penetration", name, 100))
    st.plotly_chart(style(fig, "Penetration", "%"), width="stretch")
    st.caption("Lines: median of runs. Darker shading: P10-P90 across Monte Carlo runs "
               "(simulation noise and 5G FWA price/speed draws)."
               + (" Lightest shading with dotted edges: median under the LOW and HIGH "
                  "penetration-curve calibrations (parameter uncertainty)." if ranges else
                  " Turn on 'Show calibration range' for parameter uncertainty."))

with right:
    st.subheader("Cumulative margin: scenario minus baseline")
    base = d[d.scenario == "Baseline"][["run", "month", "fiber_margin_cum"]]
    gap = d[d.scenario == "Scenario"].merge(base, on=["run", "month"], suffixes=("", "_b"))
    gap["gap"] = (gap.fiber_margin_cum - gap.fiber_margin_cum_b) / 1e6
    q = gap.groupby("month").gap.quantile([0.1, 0.5, 0.9]).unstack()
    fig = go.Figure()
    if ranges:
        lo, hi = (median_gap(ranges[c]) for c in ("low", "high"))
        fig.add_traces(range_trace(lo, hi, "Scenario", "Calibration range (LOW-HIGH curves)"))
    fig.add_traces([
        go.Scatter(x=list(q.index) + list(q.index[::-1]), y=list(q[0.9]) + list(q[0.1][::-1]),
                   fill="toself", fillcolor=f"rgba(235,104,52,{BAND_ALPHA})", line=dict(width=0),
                   hoverinfo="skip", showlegend=False),
        go.Scatter(x=q.index, y=q[0.5], mode="lines", name="Scenario minus baseline",
                   line=dict(color=COLORS["Scenario"], width=2), showlegend=False,
                   hovertemplate="Gap: $%{y:.2f}M<extra></extra>"),
    ])
    if ranges:
        fig.update_layout(showlegend=True)
    fig.add_hline(y=0, line=dict(color="gray", width=1))
    if not np.isnan(pb_row.payback_month) and pb_row.payback_month > 1:
        fig.add_vline(x=pb_row.payback_month, line=dict(color="gray", width=1, dash="dot"),
                      annotation_text=f"payback, month {int(pb_row.payback_month)}",
                      annotation_position="top left")
    st.plotly_chart(style(fig, "Cumulative margin gap ($M)"), width="stretch")
    st.caption("Above zero = scenario has earned more contribution margin to date. "
               "Upfront install costs pull acquisition-heavy scenarios below zero first."
               + (" Lightest band: median gap under the LOW and HIGH curve calibrations."
                  if ranges else ""))

# ---------------------------------------------------------------- table view & notes
with st.expander("Table view (yearly)"):
    yearly = (d[d.month.isin(range(0, months + 1, 12))]
              .groupby(["scenario", "month"])[["penetration", "subs_fiber", "fiber_revenue_cum",
                                               "fiber_margin_cum"]].median().reset_index())
    yearly["penetration"] = (yearly.penetration * 100).round(1)
    yearly[["fiber_revenue_cum", "fiber_margin_cum"]] = (
        yearly[["fiber_revenue_cum", "fiber_margin_cum"]] / 1e6).round(2)
    st.dataframe(yearly.rename(columns={
        "penetration": "Penetration (%)", "subs_fiber": "Subscribers",
        "fiber_revenue_cum": "Cum. revenue ($M)", "fiber_margin_cum": "Cum. margin ($M)"}),
        hide_index=True, width="stretch")

with st.expander("What's assumed"):
    st.markdown(f"""
- **Public data only:** built entirely from FCC Form 477 availability and Census ACS income data.
- **Calibration:** the base calibration uses own-price elasticity {elasticity['base']}, with
  sensitivity runs at {elasticity['low']} and {elasticity['high']}. You're viewing the
  **{calibration[0].upper()} penetration curve with elasticity {elasticity[calibration[1]]}**.
  Penetration curves are public benchmarks for an overbuilder competing with cable; see
  `docs/data_notes.md`.
- **Contribution margin** = revenue - cost to serve x subscribers - install cost x gross adds.
  It excludes the network build cost and any value after the selected {months}-month horizon.
- **Promo end:** the roll-off churn share leaves outright; the remaining promo subscribers
  re-shop with the chosen probability. At the default prices about 1 in 5 re-shoppers leave,
  because \\${cfg['fiber']['price']:.0f} fiber undercuts \\${cable_price:.0f} cable. At elasticity
  {elasticity[calibration[1]]}, the default promo stops beating baseline once roll-off churn
  passes about {be_text} (computed on the BASE curve, all 8 markets).
- **Faster tiers** are assumed to cost the same to serve and install as 1 Gig.
- **Stearns, MN** fiber is mostly rural telcos and co-ops with little cable overlap, so it isn't
  an overbuilder market.
""")
