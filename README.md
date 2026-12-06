# FiberSim

**An agent-based simulator of a fiber broadband launch.** Households choose between a fiber
entrant, cable, 5G fixed wireless and DSL/other; competitors respond with price cuts. Calibrated
to public FCC and Census data, with a Streamlit scenario tool.

![FiberSim app: a 12-month $45 promo in Rochester, MN, paying back against baseline in month 26](docs/img/app_promo.png)

*The app comparing a 12-month $45 launch promo with the $65 baseline in Olmsted County, MN
(Rochester). Left: penetration with P10–P90 bands. Right: cumulative margin gap; the promo pays
back in month 26.*

> Built only on public data (FCC Form 477, Census ACS) and published benchmarks.
> No T-Mobile internal data is used, and this is not affiliated with T-Mobile.

## Headline findings

Across 8 Midwest markets with a 2026 launch, compared on **60-month contribution margin** (revenue
minus serving and install costs):

1. **A launch promo beats a permanent price cut.** $45 for 12 months, then $65, earns **28% more
   margin** than launching at $65, and pays back in month 25. It wins at every price sensitivity
   tested (+15% to +44%). The promo stops paying only if more than **27–30%** of promo customers
   leave when it ends (17–19% in the least price-sensitive case).
2. **A permanent $10 cut buys share, not profit.** It adds 12 points of penetration but only
   breaks even on margin by month 60. Whether it wins depends entirely on how price-sensitive
   customers are (−18% to +24%), which isn't known well enough to bet on.
3. **2 Gig at the same price is a reliable margin win (+13% to +25%)** if it costs no more to
   serve. Charging $10 more for 2 Gig is not: it loses a quarter of subscribers and only wins if
   customers are price-insensitive.
4. **A cable price response is the biggest risk.** A $15 cable cut six months after launch takes
   6 points off penetration and **23–37% off margin**, more than any offer change adds.

The one-page memo for leadership is [`docs/findings.md`](docs/findings.md).

## Try it

```bash
pip install -r requirements.txt
streamlit run app/streamlit_app.py
```

Pick a market, start from a preset scenario (or `?preset=a2` in the URL), and adjust price,
speed, promo, roll-off churn, competitor response and costs. A single market takes ~1.5 s; all 8
take ~6 s.

## How it works

```
FCC Form 477 (availability by census block, 2016-2021) ┐
Census ACS 2020-24 (households, income by tract)       ├─► DuckDB + SQL ─► tract seed table
Census 2010/2020 block household counts                ┘                         │
                                                                                 ▼
          households as agents (1 agent = 10 households): income, available options,
          current provider, tenure, contract
                                                                                 │
   each month: 5G FWA availability ramps up · competitor price rules check triggers ·
   a share of households re-shop and choose by multinomial logit
                                                                                 │
                  Monte Carlo (40 runs) ─► P10 / P50 / P90 penetration, revenue, margin
```

- **Choice model:** utility = brand constant + price (scaled by income) + log speed + word of
  mouth (share of tract neighbors on fiber) − switching cost (rising with tenure).
- **Competitors:** rule-based price cuts by cable or FWA, triggered N months after launch or
  when fiber penetration crosses a threshold.
- **Economics:** contribution margin = revenue − $20/month to serve × subscribers − $500 per
  install × gross adds. Both costs are labeled assumptions.
- **Promo end:** a direct roll-off churn share leaves, and the remaining promo customers re-shop
  at an elevated rate.

## Data

| Source | Used for |
|---|---|
| [FCC Form 477](https://www.fcc.gov/general/broadband-deployment-data-fcc-form-477) fixed broadband deployment, Dec 2016/2018/2020/2021 (MN, IN, IA) | Which technologies reach each block; fiber build year per market |
| [Census ACS 5-year 2020–2024](https://api.census.gov/data/2024/acs/acs5) (B11001, B19001, B19013) | Households and income distribution by tract |
| Census 2010 SF1 / 2020 PL block counts | Households per block, matched to each filing's block vintage |

Three data issues found and fixed along the way are written up in
[`docs/data_notes.md`](docs/data_notes.md):
- The FCC switched census-block vintage in 2021, which made coverage look like it fell 40 points.
- Form 477 fixed wireless overstates real 5G FWA competition.
- Fiber build age has to be inferred from four filings.

Every number that isn't data lives in [`config/assumptions.yaml`](config/assumptions.yaml) with
its source or the word ASSUMPTION.

## Calibration and validation

- **Penetration curve:** public-benchmark curve for an overbuilder against cable: 15 / 24 / 30 /
  34 / 37% in years 1–5. LOW and HIGH bands come from altnet cohort data, Frontier, AT&T and
  RVA/FBA figures.
- **Price sensitivity:** set so fiber's own-price elasticity is **−2.5**, from the own-firm range
  in *Review of Network Economics* (2023). Sensitivity runs at −1.75 and −3.5.
- **Fit:** each market is simulated from its own estimated build year. Brand appeal, re-shop rate
  and word of mouth are fit by grid search plus Nelder-Mead.
- **Validation:** one market per group is held out of the fit.

| | Train (5 markets) | Holdout (Story, Vigo, Stearns) |
|---|---|---|
| MAPE vs benchmark curve | 4.3% | 10.3% (6.4% excluding Stearns) |

Stearns, MN misses by 18%. Its fiber is mostly rural telcos and co-ops, with cable in only 61% of
the fiber footprint (86–95% elsewhere), so the overbuilder curve doesn't describe it.

## Limitations

- **Calibrated to benchmarks, not observed take rates.** No public source reports fiber
  subscribers by provider and county, so validation tests whether behavior carries across
  markets, not whether it matches local reality.
- **Several behaviors aren't pinned down by the data:** price vs speed sensitivity (set from an
  elasticity benchmark and a $3.47/month value for 1→2 Gig), switching cost, and word of mouth.
  Word of mouth fits anywhere from 0.03 to 0.99.
- **Roll-off churn is unknown.** The model reports the break-even rate instead of assuming one.
- **Margin excludes** the network build and anything after month 60. 2 Gig is assumed to cost
  the same as 1 Gig.
- **Competitors follow fixed rules**, not strategic best responses.
- **Uncertainty bands** are Monte Carlo spread; parameter uncertainty is shown by the sensitivity
  runs instead.
- **Form 477 ends in Dec 2021,** so footprints are as of then, and 5G FWA reach after 2021 is
  an assumed ramp.

## Repository

```
app/streamlit_app.py        scenario tool
config/                     assumptions.yaml (all assumptions), markets.yaml, calibrated_params.yaml
sql/                        DuckDB staging -> availability -> market panel -> build age
src/fibersim/               data, pipeline, agents, choice, competitors, simulate, calibrate, scenarios
data/processed/             small exports the app runs from + scenario/calibration results
docs/                       findings.md (memo), data_notes.md (data issues & method detail)
tests/                      pytest: choice model, simulation step, margin accounting, scenarios
```

**Reproduce from scratch:**
1. Put the FCC Form 477 state zips in `data/raw/fcc477/` (manual download).
2. Set `CENSUS_API_KEY` in `.env`.
3. Run:

```bash
pip install -r requirements-dev.txt
python -m fibersim.data          # Census pulls + filter Form 477 to the 8 counties
python -m fibersim.pipeline      # DuckDB/SQL build, exports runtime tables
python -m fibersim.calibrate     # ~8 min, 5 calibrations in parallel
python -m fibersim.scenarios     # ~10 min, scenario tables and break-even sweep
pytest
```
(Run with `src/` on `PYTHONPATH`, e.g. `PYTHONPATH=src python -m ...`.)
