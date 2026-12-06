# FiberSim: simulating a fiber broadband launch

**Live app: [feven-fibersim.streamlit.app](https://feven-fibersim.streamlit.app)**

An agent-based simulator of a fiber internet launch. About 468,000 real households choose between
a new fiber provider, cable, 5G home internet and DSL, while competitors respond with price cuts.
It is built on public FCC and Census data and calibrated to published industry benchmarks.

[![FiberSim app: all 8 markets, a $45 launch promo vs the $65 baseline, paying back in month 29](docs/img/app_promo.png)](https://feven-fibersim.streamlit.app)

*The app's opening view: a $45 launch promo (each customer's first 12 months) against a $65
launch across 8 markets. The promo costs margin up front (installs plus discount), then
overtakes the baseline in month 29.*

> Public data only: built entirely from FCC Form 477 availability and Census ACS income data,
> calibrated to published industry benchmarks.

## Why I built this

I wanted to learn agent-based simulation properly, not from a tutorial but by building a real one
end to end:
- preparing messy public data in SQL
- modeling how households choose
- calibrating it to industry benchmarks
- testing it on markets it hadn't seen

Fiber broadband was a good fit because the data is public and the business questions are
concrete.

## Key findings

Compared on **5-year (60-month) contribution margin** (revenue minus serving and install costs)
across all 8 markets:

1. **A launch promo beats a permanent price cut.**
   - The offer: customers who join in the first year pay $45 for their first 12 months, then
     $65.
   - It earns **27% more margin** ($96.5M vs $76.2M) and pays back in **month 29**.
   - It wins at every price sensitivity tested (**+12% to +45%**).
   - It stops paying only if more than **28–31%** of promo customers leave when their promo ends.
   - The size of the gain is likely overstated: year-1 penetration under the promo (24.5%) runs
     above the 9–19% benchmark, because the model has no cap on installs.
     The direction holds at every elasticity.
2. **A permanent $10 price cut buys market share, not profit.**
   - Penetration rises **12 points** (45% vs 31% at 5 years), but margin only **breaks even by
     month 60**.
   - The result swings from **−18% to +24%** depending on how price-sensitive customers are.
3. **Offering 2 Gig at the 1 Gig price is a reliable win:** **+18% margin** (+13% to +25%), if it
   costs no more to serve. Charging $10 extra for 2 Gig loses **a quarter of subscribers** and only
   pays off if customers aren't price-sensitive.
4. **A cable price response is the biggest risk.** A $15 cable cut six months after launch takes
   **6 points off penetration and 29% off margin** (23–37% across sensitivities). That is more
   than any of the offer changes above adds.

The one-page leadership memo is [`docs/findings.md`](docs/findings.md).

## What I accomplished

- **Data pipeline:** processed **903,000** FCC Form 477 records (125 MB of state files, 4 filings
  from 2016–2021, 177 providers, 46,669 census blocks) with **DuckDB + SQL**. Joined them to
  Census household and income data for **276 tracts** and **467,874 households** in 8 counties
  across MN, IN and IA.
- **Data quality:** found and fixed a silent **29% join loss** caused by the FCC's switch to 2020
  census blocks, and added a data-quality table that checks the block match on every build.
- **Simulator:** built households as agents (1 agent = 10 households) with income, available
  options, provider, tenure and contracts. Choices use a **multinomial logit** with price, speed,
  word of mouth and switching costs. Cable and 5G FWA price responses are configurable, and
  **40-run Monte Carlo** gives uncertainty bands.
- **Calibration:** fit to published penetration curves (15% → 37% over 5 years) and a **−2.5
  price elasticity** from the economics literature. Ran **5 calibrations** in parallel for
  sensitivity bands.
- **Validation:** held one market from each group out of the fit. Error vs the benchmark curve
  was **4.3%** on training markets and **10.3%** on held-out ones (6.4% excluding one rural co-op
  market, explained below).
- **Business analysis:**
  - **5 launch scenarios vs a baseline** at **36 and 60 months**, reporting penetration, revenue, contribution
    margin and payback month.
  - A **robustness check** across 3 price elasticities.
  - A **break-even sweep** (0–50% churn) that turns an unknown, promo churn, into a tripwire
    leadership can monitor.
- **Product:** a **Streamlit** app with presets, sliders for price, speed, promo, churn,
  competitor response and costs, and charts with P10–P90 bands and a payback marker. It runs in
  ~6 s for all 8 markets and is deployed on Streamlit Community Cloud.
- **Engineering:** **42 pytest tests** covering the choice model, the monthly simulation step,
  margin accounting, promo churn and scenario math. Every assumption is labeled in one config
  file.

## Tech stack / what I used

| Tool | What I used it for |
|---|---|
| **FCC Form 477** (fixed broadband deployment, Dec 2016/2018/2020/2021) | Which technologies (fiber, cable, fixed wireless) reach each census block; estimating when fiber was built in each market |
| **Census ACS 5-year 2020–2024** (via Census API) | Households and income distribution by tract, which give agent incomes |
| **Census 2010 SF1 / 2020 PL** | Household counts per block, matched to each FCC filing's block vintage |
| **Published benchmarks** (ISPreview altnet cohorts, Frontier, AT&T, RVA/FBA, *Review of Network Economics* 2023) | Calibration targets: fiber penetration by year since build, own-price elasticity |
| **DuckDB + SQL** | Staging, block-vintage detection, availability by tract, market panel, build-age estimation |
| **Python** (pandas, NumPy) | Agents, choice model, monthly simulation, Monte Carlo, scenario analysis |
| **SciPy** | Calibration: grid search plus Nelder-Mead optimization |
| **Streamlit + Plotly** | Interactive scenario app with uncertainty bands |
| **pytest** | 42 tests on the model and scenario logic |
| **YAML config** | Every assumption in one labeled file (`config/assumptions.yaml`) |
| **Git / GitHub / Streamlit Community Cloud** | Version control and deployment |

## How it works

```
   FCC Form 477          Census ACS           Census block counts
  (who serves which     (households, income   (2010 & 2020 blocks)
   census block)         by tract)
        └──────────────────────┼──────────────────────┘
                               ▼
                    DuckDB + SQL pipeline
             (vintage check, coverage by tract, build age)
                               ▼
         ~47,000 household agents in 8 markets (1 agent = 10 households)
                               ▼
   ┌──────────────────── every month for 5 years ────────────────────┐
   │  5G home internet reaches more homes (assumed ramp)              │
   │  Competitors check their rules -> may cut price                  │
   │  ~13% of households re-shop and pick an option by:               │
   │     price (by income) + speed + neighbors on fiber - switch cost │
   └──────────────────────────────────────────────────────────────────┘
                               ▼
   Monte Carlo (40 runs) -> penetration, subscribers, revenue, margin, payback
                               ▼
         Calibrated to benchmark curves · validated on held-out markets
                               ▼
                       Streamlit scenario app
```

**Contribution margin** = revenue − $20/month to serve each subscriber − $500 per new install.
Both costs are labeled assumptions you can change in the app.

## Data challenges I solved

Full write-ups are in [`docs/data_notes.md`](docs/data_notes.md).

1. **Coverage looked like it collapsed 40 points in a year.**
   - Cable coverage in Bloomington, IN "fell" from 95% to 57% between 2020 and 2021.
   - **Cause:** the FCC switched to 2020 census blocks, and 29% of block codes silently dropped
     out of the join.
   - **Fix:** the pipeline now detects each filing's block vintage from the data and joins it to
     the matching Census year. Every year now matches 100%, checked on every build.
2. **FCC data overstates fixed-wireless competition.**
   - Form 477 shows fixed wireless "available" to 72–100% of households, but much of it is legacy
     service at 2–25 Mbps.
   - **Approach:** FCC coverage became an upper bound only; modern 5G home internet is modeled as
     an explicit, labeled ramp.
3. **No build dates in the data.**
   - Fiber build year was inferred from 4 filings: when the market's lead fiber provider first
     reached half its 2021 footprint.
   - Includes noise handling, and flags markets built before the first filing.
4. **No public subscriber counts to calibrate to.**
   - Calibrated to published industry curves instead, with LOW/HIGH bands.
   - Tested on held-out markets rather than claiming a fit to local reality.
5. **Some model settings can't be identified from the data.**
   - Penetration curves can't separate price sensitivity from speed sensitivity, so price
     sensitivity is anchored to a published elasticity, with sensitivity runs at −1.75 and −3.5.
   - The model was also checked so that a 1 → 2 Gig upgrade is worth less than a $10 price cut.
6. **The worst held-out market wasn't the model's fault.**
   - Stearns County, MN missed by 18%.
   - Its fiber comes mostly from rural telcos and co-ops, and only 61% of its fiber footprint has
     cable (86–95% elsewhere). The benchmark for commercial overbuilders doesn't describe it.

## Limitations & assumptions

- **Calibrated to benchmarks, not observed take rates.** No public source reports fiber
  subscribers by provider and county.
- **Key behaviors are assumptions:**
  - Price elasticity (−2.5), the value of extra speed ($3.47/month for 1 → 2 Gig), switching cost.
  - Word of mouth is weakly identified (it fits anywhere from 0.03 to 0.99).
- **Promo roll-off churn is unknown.** The model reports the break-even rate instead of guessing.
- **No cap on how fast customers can be connected**, and every home is passed from day 1. With a
  deep promo, year-1 penetration runs to 24.5%, above the 9–19% benchmark, so the promo's gain
  is an upper-end estimate.
- **Costs ($20/month to serve, $500 per install) are assumptions.** Margin excludes the network
  build and anything after month 60. 2 Gig is assumed to cost the same as 1 Gig.
- **Competitors follow fixed rules**, not strategic best responses.
- **FCC Form 477 ends in December 2021,** so footprints are as of then, and 5G home internet reach
  after 2021 is an assumed ramp.
- **The darker uncertainty band shows simulation noise.** Parameter uncertainty is covered by the
  sensitivity runs, and in the app by an optional lighter LOW–HIGH calibration band.

Every assumed number is in [`config/assumptions.yaml`](config/assumptions.yaml) with its source
or the label ASSUMPTION.

## How to run locally

```bash
git clone https://github.com/feven-ab/fibersim.git
cd fibersim
pip install -r requirements.txt
streamlit run app/streamlit_app.py
```

The app runs from the small files in `data/processed/`; no API key or raw data is needed. Add
`?preset=a1` (or `b`, `c1`, `c2`, `baseline`) to the URL to open another scenario, and
`?range=1` to show the LOW–HIGH calibration range.

**Rebuild everything from raw data:**
1. Download the FCC Form 477 state zips for MN, IN and IA into `data/raw/fcc477/`.
2. Put a free Census API key in `.env` as `CENSUS_API_KEY=...`.
3. Run:

```bash
pip install -r requirements-dev.txt
export PYTHONPATH=src
python -m fibersim.data         # Census pulls + filter Form 477 to the 8 counties
python -m fibersim.pipeline     # DuckDB/SQL build, exports runtime tables
python -m fibersim.calibrate    # ~8 min: 5 calibrations in parallel
python -m fibersim.scenarios    # ~10 min: scenario tables + churn break-even sweep
python app/precompute.py         # ~5 min: cache the app's preset views for instant loading
pytest
```

```
app/              Streamlit app
config/           assumptions.yaml, markets.yaml, calibrated_params.yaml
sql/              DuckDB pipeline (staging -> availability -> market panel -> build age)
src/fibersim/     data, pipeline, agents, choice, competitors, simulate, calibrate, scenarios
data/processed/   small exports the app runs from + scenario and calibration results
docs/             findings.md (leadership memo), data_notes.md (data issues & method)
tests/            pytest suite
```
