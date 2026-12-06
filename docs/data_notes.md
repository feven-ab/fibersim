# Data notes

Three data issues shaped how FiberSim uses public FCC data. Each one was found by a check in
the pipeline, not assumed in advance. All numbers below come from `data/processed/fibersim.duckdb`.

Sources: FCC Form 477 Fixed Broadband Deployment (state files for MN, IN, IA; Dec 2016, Dec 2018,
Dec 2020, Dec 2021), Census 2010 SF1 and 2020 PL 94-171 block counts of occupied housing units,
and Census ACS 2020–2024 5-year tract data. Public data only.

---

## 1. Census-block vintage changes between Form 477 filings

**What happened.** Form 477 reports availability by census block. A first build joined every
filing to 2010 census blocks. The Dec 2021 filing then looked like a collapse in coverage: cable
availability in Monroe County, IN fell from 95% to 57% of households in a single year.

**How it was caught.** The pipeline builds a data-quality table, `dq_block_match`, that joins
each year's block codes to both 2010 and 2020 Census blocks:

| Filing | Distinct blocks | Match to 2010 blocks | Match to 2020 blocks | Vintage used |
|---|---|---|---|---|
| Dec 2016 (v2) | 37,968 | **100.0%** | 57.2% | 2010 |
| Dec 2018 (v2) | 37,968 | **100.0%** | 57.2% | 2010 |
| Dec 2020 (v1) | 37,968 | **100.0%** | 57.2% | 2010 |
| Dec 2021 (v1) | 30,414 | 71.4% | **100.0%** | 2020 |

The Dec 2021 filing switched to 2020 census blocks. About 29% of its block codes don't exist in
the 2010 geography, so those households were silently dropped by the join.

**Fix.** The block vintage is **detected from the data, not hard-coded**. `sql/01_staging.sql`
picks whichever vintage matches better for each filing year, then joins that year to household
counts from the matching Census (2010 SF1 or 2020 PL). Every year now matches 100%, and the check
re-runs on every build, so a new file with another vintage would be handled or flagged.

**Side benefit.** The 2024 ACS uses 2020 tracts. Because the Dec 2021 data is now on 2020 blocks,
which nest inside 2020 tracts, tract-level coverage lines up with ACS income data with no
crosswalk. Under the old join, 74 of 277 tracts had no coverage value; now 0 do.

**Interview version:** *"Coverage looked like it fell 40 points in a year, which isn't physically
plausible. I checked the join rate by year and found the FCC changed census geography in 2021.
I made the pipeline detect the vintage itself and added a data-quality table so it can't break
silently again."*

---

## 2. Form 477 fixed wireless overstates real FWA competition

**What the data says.** In Dec 2021, Form 477 shows fixed wireless "available" to 72–100% of
households in every study market. But advertised speeds are mostly low: the largest fixed-wireless
filers include TDS at 2 Mbps (Linn and Story, IA), King Street Wireless at 10 Mbps, and
**T-Mobile itself at 25 Mbps** (Monroe and Vigo, IN; Stearns, MN).

**Why it's overstated.** Form 477 is self-reported at census-block level: a provider that can serve
one location in a block reports the whole block. Fixed wireless is reported from radio coverage
areas rather than physical plant, which makes it especially generous. And modern 5G home internet
(the FWA that actually competes with fiber, at ~100–300 Mbps) mostly scaled up *after* 2021.

**How the model handles it.**
- `fwa` in the simulator means **modern 5G home internet**, not legacy WISP service. Legacy
  low-speed fixed wireless sits in the `other` option with DSL and satellite.
- Form 477 fixed-wireless coverage (any speed) is used only as an **upper bound** per tract.
- What 5G FWA actually reaches is an explicit **assumption** in `config/assumptions.yaml`: a ramp
  from 10% of households in 2021 to 65% by 2026, priced at $50–60/month and 100–300 Mbps (both
  drawn at random in Monte Carlo runs).
- Each household gets one fixed random draw that decides when FWA reaches it, so availability
  only grows over time and never flickers on and off.

---

## 3. Estimating fiber build age from four filings

The simulator is calibrated to penetration curves by **years since fiber was built**, so each
market needs a build date. Form 477 doesn't record build dates; they're inferred from how coverage
changes across filings (`sql/04_build_age.sql`).

**Method (deliberately simple):**
1. **Coverage series.** % of households with fiber, per filing year. Two versions:
   - *all_fiber*: any provider at ≥25/3 Mbps.
   - *lead_provider*: the market's largest fiber provider in Dec 2021 (e.g. Metronet in
     Rochester). **This is the one the simulator uses**, because it models one fiber entrant.
2. **Running maximum.** Fiber is almost never removed, so dips between filings are treated as
   reporting noise. Example: Stearns, MN all-fiber goes 12% → 26% → 22% → 24%, because CenturyLink
   reported a large footprint in 2018 and a much smaller one as "Lumen" in 2020.
3. **Build year** = when coverage first reached **half of its Dec 2021 level**, linearly
   interpolated between filings. This is the build date of the median household in today's
   footprint.
4. **Left-censoring.** If coverage was already past half in Dec 2016, the build is flagged as
   "2016 or earlier" and reported as 2016. Its true age is at least what's shown.

**Why lead provider rather than all fiber:** in Rochester and Ames, the 2018 coverage is mostly
incumbent CenturyLink fiber. Metronet's own footprint goes 0% (2018) → 74% (2020) in Rochester
and 0% → 63% in Ames, a clean overbuild around 2019. Using all fiber would date those markets
about half a year too early and mix two competitors into one curve.

| Market | Lead fiber provider (2021) | Lead coverage 2016 / 18 / 20 / 21 | Est. build year | Build age at Dec 2021 |
|---|---|---|---|---|
| Tippecanoe, IN (Lafayette) | Metronet | 70% / 80% / 80% / 83% | ≤2016 (censored) | ≥5.0 yrs |
| Linn, IA (Cedar Rapids) | ImOn | 10% / 16% / 21% / 26% | 2017.0 | 4.0 yrs |
| Monroe, IN (Bloomington) | AT&T | 2% / 16% / 20% / 31% | 2017.9 | 3.1 yrs |
| Stearns, MN (St. Cloud) | Arvig | 4% / 5% / 9% / 10% | 2018.1 | 2.9 yrs |
| Olmsted, MN (Rochester) | Metronet | 0% / 0% / 74% / 89% | 2019.2 | 1.8 yrs |
| Story, IA (Ames) | Metronet | 0% / 0% / 63% / 75% | 2019.2 | 1.8 yrs |
| Vigo, IN (Terre Haute) | Joink | 0% / 9% / 24% / 50% | 2020.1 | 0.9 yrs |
| Blue Earth, MN (Mankato) | Consolidated | 0% / 0% / 0% / 19% | 2020.5 | 0.5 yrs |

**Caveats to state plainly:**
- Four filings two years apart give build dates to roughly ±1 year.
- No Dec 2017 or Dec 2019 files were used, so interpolation spans two-year gaps.
- Lead-provider coverage counts any fiber speed and inherits Form 477's whole-block overstatement.
- Coverage % uses the matching Census year's household counts, so growth in housing between
  2010 and 2020 can shift percentages slightly between the 2020 and 2021 filings.

---

## 4. Calibration targets: public-benchmark assumptions

There's no public data on fiber subscribers by provider per county, so the model is calibrated
to **public benchmark curves** of penetration (entrant subscribers ÷ households passed) by years
since build. These are assumptions, set in `config/assumptions.yaml` with their sources.

| Years since build | 1 | 2 | 3 | 4 | 5 |
|---|---|---|---|---|---|
| LOW | 9% | 17% | 23% | 27% | 30% |
| **BASE** | **15%** | **24%** | **30%** | **34%** | **37%** |
| HIGH | 19% | 30% | 37% | 42% | 45% |

Sources, as reported by each source (cited as supplied for this project; check the original
articles before relying on exact figures):
- **ISPreview, July 2025, UK altnet cohort study:** year-1 take-up 9–19%; cohorts older than
  24 months 30–50%. Sets the LOW/HIGH ends for years 1 and 5.
- **Frontier, Q3 2023 earnings call:** base fiber footprint penetration 44%, long-term target
  45%+. **Frontier 2025 trending schedule:** base fiber ~48%.
- **AT&T via Light Reading, 2022:** 37% penetration across its entire fiber footprint,
  including new builds.
- **RVA / Fiber Broadband Association:** ~40% average fiber take rate.

**Why BASE reaches 37% and not 45%+:** Frontier's figures are for an *incumbent phone company*
upgrading its own copper customers, who are already its subscribers. Metronet / T-Mobile Fiber
are *overbuilders* that win every customer from incumbent cable, so BASE ends near AT&T's
footprint-wide 37% and the RVA ~40% average rather than Frontier's mature levels. Years 2–4 of
LOW and HIGH are interpolated (an assumption).

## 5. Calibration and validation

**What is fit.** The fit has two layers.
- **Price sensitivity (`beta_price`)** is set so fiber's **own-price elasticity** matches an
  assumed public benchmark (section 5a). Penetration curves can't pin it down.
- **Curve shape.** A 5-point curve pins down three things, so three choice parameters are fit
  to it:
  - `asc_fiber`: fiber's baseline appeal, which sets where the curve levels off.
  - `reeval_rate`: share of households re-shopping each month, which sets how fast it rises.
  - `beta_wom`: word of mouth, which sets whether the curve is S-shaped or concave.

The two layers interact (a lower price weight raises fiber's appeal at $65, which `asc_fiber`
then offsets), so they alternate: fit the curve, measure the elasticity, rescale `beta_price`,
re-fit the curve. This repeats until the simulated elasticity is within 0.05 of the target
(1 to 5 rounds). The speed weight is tied to `beta_price` so that 1 → 2 Gig stays worth
**$3.47/month** to a reference-income household.

Switching cost stays fixed at 2.0. In early runs that fit it too, fits with switching cost
anywhere from ~0 to 2 were almost identical (a ridge in the objective), so it isn't identified
by these data.

**How.** Each training market is simulated from **its own estimated build year** for 5 years,
so it faces the competition of that era: a 2016 build sees no 5G FWA until 2021, while a 2020
build meets FWA in its first years. The fit minimizes squared error between the *average*
training-market curve and the target. Method: a deterministic grid (9 × 8 × 5 points), then
Nelder-Mead refinement, with common random numbers so the objective doesn't jump between
evaluations. Nelder-Mead alone was tried first and was unreliable: the best fits sit on a
boundary (word of mouth ≈ 0), where it stalls. Later rounds of the elasticity loop restart
Nelder-Mead from the previous solution instead of re-running the grid.

### 5a. Price elasticity: public-benchmark assumption

| Elasticity band | Target | Simulated | beta_price (per $, ref. income) | Implied beta_speed |
|---|---|---|---|---|
| LOW (less price-sensitive) | −1.75 | −1.72 | −0.0221 | 0.111 |
| **BASE** | **−2.5** | **−2.49** | **−0.0345** | **0.173** |
| HIGH (more price-sensitive) | −3.5 | −3.48 | −0.0500 | 0.250 |

**Definition.** Elasticity is measured in the model as the arc elasticity of fiber subscribers
at month 36 for a ±$5 change around the $65 list price. It covers a 2026 launch in the five
training markets, with the same random draws at both prices. It is the entrant's **own-firm**
elasticity: cable and FWA prices stay fixed.

**Sources** (public-benchmark assumption, as supplied for this project):
- **Review of Network Economics (De Gruyter, 2023, doi 10.1515/rne-2023-0054):** market demand
  elasticity 1.72; own-firm elasticity ~2.5 to 4.0 after FWA entry. BASE sits at the low end of
  the own-firm range; LOW is near the market-level figure.
- **Sawadogo, job market paper (US broadband demand system):** ~−5.85 plan-level elasticity.
  Cited as an upper reference only, because a single plan has closer substitutes (the same
  firm's other tiers) than a firm does.

The previous value (`beta_price` = −0.05, never calibrated) gave −3.48, near the top of the
own-firm range. That is now the HIGH sensitivity run.

**Noise.** With 10 runs per market, the measured elasticity moves by about ±0.1 to 0.2 between
nearby parameter values; the LOW-curve fit went −2.58, −2.61, −2.83, −2.54 before settling.
Treat simulated elasticities as accurate to about ±0.15.

### 5b. Fitted parameters

`config/calibrated_params.yaml`, keyed by [curve band][elasticity band]:

| Curve band | Elasticity | beta_price | asc_fiber | reeval_rate (per month) | beta_wom |
|---|---|---|---|---|---|
| LOW | −2.5 | −0.0310 | −0.55 | 0.098 | 0.99 |
| **BASE** | **−2.5** | **−0.0345** | **−0.34** | **0.131** | **0.03** |
| HIGH | −2.5 | −0.0358 | −0.19 | 0.144 | 0.21 |
| BASE | −1.75 | −0.0221 | −0.33 | 0.148 | 0.25 |
| BASE | −3.5 | −0.0500 | −0.43 | 0.131 | 0.03 |

Faster benchmark curves need more frequent re-shopping.

**Word of mouth is weakly identified.** `beta_wom` ranges from **0.03 to 0.99** across these
fits, and the BASE value is at the lower bound of zero. Before the elasticity change it ranged
0.14 to 1.03, with no consistent order across bands. Like switching cost, it trades off against
the other parameters. The benchmark curves are concave (fast start, then flattening), which
leaves little contagion for word of mouth to explain. A small asc/re-shop change can stand in
for it. So:
- **Don't interpret `beta_wom` as a measured neighborhood effect.** The data say "not much S-shape,"
  not "word of mouth is 0.03."
- Scenario results that depend on contagion (e.g. targeting dense neighborhoods first) are not
  supported by this calibration.
- Identifying it would need curves at a finer geography or monthly adds early in a build,
  where an S-shape would show.

### 5c. Validation on held-out markets

**Design.** One market from each group is held out of the fit: **Story, IA** (mature),
**Vigo, IN** (building) and **Stearns, MN** (cable-heavy). Each market's P50 curve from 20
Monte Carlo runs is compared with the target.

| Market | Group | Role | Build year | MAPE (BASE) | RMSE (pts) |
|---|---|---|---|---|---|
| Olmsted, MN | mature | train | 2019.2 | 4.8% | 1.7 |
| Tippecanoe, IN | mature | train | ≤2016 | 4.8% | 1.6 |
| Monroe, IN | building | train | 2017.9 | 2.6% | 0.7 |
| Blue Earth, MN | building | train | 2020.5 | 4.2% | 1.5 |
| Linn, IA | cable-heavy | train | 2017.0 | 5.2% | 1.8 |
| **Story, IA** | mature | **holdout** | 2019.2 | **3.9%** | 1.4 |
| **Vigo, IN** | building | **holdout** | 2020.1 | **8.9%** | 2.8 |
| **Stearns, MN** | cable-heavy | **holdout** | 2018.1 | **18.1%** | 5.5 |
| *Average* | | *train / holdout* | | *4.3% / 10.3%* | *1.4 / 3.2* |

Average MAPE, train / holdout, for the other fits: LOW curve 4.6% / 11.9%; HIGH curve 4.9% /
9.1%; BASE curve at −1.75 elasticity 4.6% / 11.7%; at −3.5, 5.1% / 10.4%.

**Reading the errors.** The errors follow build timing, not randomness:
- Markets built **before** 5G FWA arrived (Tippecanoe, Linn, Stearns) run *above* the
  benchmark by years 4–5.
- Markets built **into** the FWA ramp (Vigo, Blue Earth) level off *below* it.

**Why Stearns misses (18% MAPE; it runs high, 43% by year 5 vs 37%).** Stearns is not the
kind of market the benchmark describes:
- **Who builds fiber there.** The benchmark curve is for a *commercial overbuilder* entering
  against incumbent cable (Metronet / T-Mobile Fiber, AT&T). In Stearns, ~12,000 of the ~16,000
  fiber-passed households in Dec 2021 are served by **rural telcos and co-ops**: Arvig (5,766),
  Albany Mutual Telephone (3,994), Meeker Cooperative (1,716), Benton Cooperative (338), Upsala
  Cooperative (223). These typically upgrade their own DSL customers rather than winning them
  from cable.
- **Less cable in the fiber footprint.** Only **61%** of households in Stearns' fiber footprint
  also have cable, vs **86–95%** in the other seven markets. With fewer cable customers to win
  over, the model correctly gives fiber a higher take rate there.
- **So the "miss" is mostly the target, not the model.** Applying a commercial-overbuilder curve
  to a rural co-op footprint is a category mismatch. There's no public take rate for these
  providers, so the miss is reported as is rather than re-targeted. Excluding Stearns, holdout
  MAPE is 6.4%.
- Stearns stays in the validation set because it shows the model *responding to competition* in
  the right direction. It should not be read as an overbuilder market in Phase 4.

**Important caveat:** the benchmark is one curve for every market, so "error" here mixes model
error with differences between markets that the model is *meant* to produce. This validation
tests whether household behavior fit on some markets carries over to markets with different
incomes, competition and timing. It is not a test against observed local take rates, which
aren't public.

## 6. Effect-size check: speed vs price, now with margin

Penetration curves can't separate how much customers care about speed versus price, so the
price weight is set from the elasticity benchmark (section 5a), and the speed weight from a
$3.47/month willingness to pay for 1 → 2 Gig. Setup: launch in 2026, 20 runs per market, all 8
markets combined, month-36 results (`data/processed/effect_size_check.csv`).

**Contribution margin** = fiber revenue − $20/month cost to serve × subscribers − $500 install
and acquisition cost × gross adds (both **assumptions** in `config/assumptions.yaml`,
`economics`). It excludes the network build, which is sunk and the same in every scenario.
"Run-rate" is the month-36 monthly margin before that month's installs: subscribers × (price −
$20).

**−$10/month on the $65 list price, by elasticity (BASE curve):**

| Elasticity | Δ penetration | Δ 36-mo revenue | Δ 36-mo margin | Δ month-36 run-rate margin |
|---|---|---|---|---|
| −1.75 | +8.0 pts | +10% | **−72%** | +2% |
| **−2.5 (BASE)** | **+11.7 pts** | **+24%** | **−43%** | **+15%** |
| −3.5 | +17.0 pts | +42% | **−16%** | +31% |
| −2.5, LOW curve | +9.2 pts | +24% | −52% | +15% |
| −2.5, HIGH curve | +14.0 pts | +22% | −37% | +12% |

**1 Gig → 2 Gig at the same price:** +3.2 pts (+2.2 at −1.75, +4.4 at −3.5), revenue +12%,
36-month margin +24%. This assumes 2 Gig costs no more to serve or install.

- **Speed < price on penetration: still passes** at every elasticity (+3.2 vs +11.7 pts at BASE).
- **"Cut price" does not win on margin within 36 months at any elasticity.** Each extra customer
  costs $500 up front, and every existing customer pays $10 less, so 36-month margin falls 16–72%.
- **It does raise the monthly run rate** at −2.5 and −3.5 (+15%, +31%). Over 60 months, the
  cut breaks even at month 60 at −2.5, pays back at month 40 at −3.5, and never pays back at
  −1.75, where the run rate barely moves (+2%). See section 7.
- Revenue no longer jumps implausibly: +24% at BASE, vs +42% under the old, uncalibrated price weight.

## 7. Phase 4 scenarios

2026 launch, 40 runs per market, all 8 markets combined, BASE curve
(`data/processed/scenario_results.csv`; monthly P10/P50/P90 curves at −2.5 in
`scenario_curves.csv`). Every scenario is run at all three price elasticities.

**Why 60 months as well as 36.** Each new subscriber costs $500 up front and pays back over time.
In a 36-month window, scenarios that add customers (a1, a2) are charged the full install cost
but collect only part of the payback. Scenarios that lose customers (c2) look better than they
are. 60 months shows more of the payback, but not all of it: value from subscribers after
month 60 is still left out.

**Payback month** = first month from which the scenario's cumulative margin stays at or above
baseline through month 60. It is the median over runs of the paired gap (same run = same
households and random draws), so Monte Carlo noise mostly cancels. "Behind from month N" means
the scenario ends behind and has been since month N.

**Robust?** = the 60-month margin verdict (better or worse than baseline) is the same at
elasticities −1.75, −2.5 and −3.5.

### Final scenario table (elasticity −2.5; robustness across all three)

| Scenario | Pen. 36 / 60 | 36-mo margin (vs base) | 60-mo margin (vs base) | Payback vs baseline | 60-mo margin verdict at −1.75 / −2.5 / −3.5 | Robust? |
|---|---|---|---|---|---|---|
| Baseline ($65, 1 Gig) | 25.2% / 30.6% | $17.7M | $76.2M | – | – | – |
| (a1) −$10 list price | 36.9% / 45.2% | $10.1M (−43%) | $76.2M (±0%) | month 60 (break-even) | − / ≈0 / + | **no** |
| (a2) $45 promo, 12 mo per customer (30% re-shop) | 30.7% / 33.2% | $24.5M (+38%) | $96.5M (+27%) | month 29 | + / + / + | **yes** |
| (b) Cable −$15 at month 6 | 19.0% / 22.5% | $13.0M (−27%) | $54.1M (−29%) | never; behind from month 26 | − / − / − | **yes** (worse) |
| (c1) 2 Gig, same price | 28.5% / 34.6% | $21.8M (+23%) | $90.2M (+18%) | month 21 | + / + / + | **yes** |
| (c2) 2 Gig at $75 | 19.3% / 23.2% | $23.5M (+33%) | $80.2M (+5%) | ahead from start | + / + / − | **no** |

60-month margin vs baseline by elasticity (−1.75 / −2.5 / −3.5): a1 −18% / 0% / +24%;
a2 +12% / +27% / +45%; b −23% / −29% / −37%; c1 +13% / +18% / +25%; c2 +18% / +5% / −7%.

### How the promo works (scenario a2)

The promo is tracked **per customer**, not as a launch-window price:
- **Who is eligible:** households that join fiber in months 1–12 after launch
  (`promo_window_months`).
- **What they pay:** $45 for their own first 12 months, counted from the month they join
  (`promo_months`), then the $65 list price.
- **Roll-off is staggered:** a customer who joins in month 3 rolls off in month 15, and one who
  joins in month 11 rolls off in month 23. So roll-offs are spread over months 13–24 instead of
  all landing in month 13.
- **Offered once:** households that leave and come back later pay list price.
- **Who sees which price:** non-subscribers see $45 while the window is open, and $65 after
  it closes.

An earlier version charged the whole market $45 for months 1–12. Moving to per-customer timing
changed (a2) from +28% to **+27%** 60-month margin, and payback from month 25 to **month 29**.
Customers who join late in the window now keep the discount until as late as month 24.

### Promo-end churn

In their own roll-off month, each promo subscriber re-shops with probability `promo_end_reshop`
instead of the normal ~13%/month. They compare the $65 list price with competitors' current
prices, and still face the usual switching cost. **Assumption** in `config/assumptions.yaml`,
with sensitivity 15% / 30% / 50%.

| Promo-end re-shop | Promo subscribers who actually leave | Pen. 36 / 60 | 60-mo margin vs base (−1.75 / −2.5 / −3.5) | Payback (−2.5) | Robust? |
|---|---|---|---|---|---|
| 15% | 2.8% | 31.0% / 33.4% | +14% / +29% / +49% | month 28 | yes |
| **30%** | **5.9%** | 30.7% / 33.2% | +12% / +27% / +45% | month 29 | yes |
| 50% | 9.5% | 30.3% / 33.1% | +9% / +23% / +39% | month 30 | yes |

**Only about 1 in 5 re-shoppers leaves.** At $65, fiber is still $10 cheaper than cable and
faster than FWA, and leaving costs the usual switching cost. So even a 50% re-shop rate means
about 10% churn at roll-off. Because that's probably too mild, a direct roll-off churn
parameter was added and swept to find the break-even rate (next section).

### Roll-off churn: break-even instead of a benchmark

There's no public figure for how many promo customers leave at roll-off, so the model doesn't
assume one. A direct **roll-off churn** parameter (`fiber.promo_rolloff_churn`) makes that share
of promo subscribers leave when the promo ends, whatever the switching cost. Leavers pick among
their other options with the logit model. The rest still re-shop as above.

Sweeping it from 0% to 50% in 5-point steps (20 runs per market, all 8 markets,
`data/processed/promo_rolloff_sweep.csv`) gives the churn rate at which (a2) stops beating
baseline on 60-month margin (linear interpolation between steps):

| Elasticity | Break-even churn, roll-off churn only | Break-even, plus 30% elevated re-shop |
|---|---|---|
| −1.75 | 18% | 17% |
| **−2.5** | **31%** | **28%** |
| −3.5 | 40% | 37% |

**Promo wins unless more than ~28–31% of promo customers leave at roll-off** (BASE). That
falls to ~17–18% if customers are less price-sensitive (−1.75), and rises to ~37–40% if they
are more price-sensitive (−3.5). Payback slips as churn rises. At −2.5, it goes from month 28
with no churn to month 31 at 10%, month 39 at 20%, and month 56 at 30%.

Margin vs baseline at −2.5 by churn (roll-off churn only): 0% → +29%, 10% → +20%,
20% → +10%, 30% → +1%, 40% → −9%, 50% → −18%.

### What holds and what doesn't

- **Robust across elasticities:** the 12-month promo beats baseline on 60-month margin (+12% to
  +45%) with the re-shop mechanism. It keeps winning up to 17–18% direct roll-off churn even
  in the least price-sensitive case. 2 Gig at the same price also wins (+13% to
  +25%), and a cable price cut hurts (−23% to −37%).
- **Not robust:**
  - **A permanent −$10 cut depends entirely on elasticity.** It loses 18% of 60-month margin at
    −1.75, breaks even at −2.5 (month 60), and gains 24% at −3.5. It should not be recommended
    without a better elasticity estimate.
  - **2 Gig at $75 wins only when customers are less price-sensitive.** Its margin lead comes from
    paying for fewer installs. At −3.5 it falls behind from month 46.
- **Why promo beats a permanent cut:** the promo buys most of the extra customers at a 12-month
  discount, while −$10 gives the discount to every customer forever.

**Caveats:**
- 2 Gig is assumed to cost the same to serve and install as 1 Gig.
- Margin excludes the network build and any value after month 60.
- P10–P90 ranges reflect Monte Carlo spread only, not parameter uncertainty; the elasticity
  sensitivity above is the main parameter check. The app can also show a lighter band for the
  LOW–HIGH curve calibrations ("Show calibration range").
- The promo's year-1 penetration is above the benchmark range; see the next subsection.
- Stearns has the highest penetration in every scenario, for the reasons in section 5c.

### Year-1 check: the promo runs above the 9–19% benchmark

Month-12 penetration for a 2026 launch (all 8 markets, BASE, −2.5, `scenario_curves.csv`):

| Scenario | Month-12 penetration (P10–P90) | Range across the 8 markets |
|---|---|---|
| Baseline ($65) | 12.1% (11.9–12.5%) | 11.9–14.4% |
| (a1) −$10 list price | 17.6% (17.2–18.1%) | 16.6–19.7% |
| **(a2) $45 promo, 12-month window** | **24.5% (24.3–25.2%)** | **22.5–26.8%** |

The baseline and the −$10 cut sit inside the 9–19% year-1 range from the altnet cohort study.
(The baseline sits below the 15% BASE target because a 2026 launch meets mature 5G FWA. The
calibration markets were built in 2016–2020.) **The promo is 5–8 points above the top of the
range.**

Why it's still above:
- **A large price cut applied to everyone who shops in year 1.** For 12 months, every household
  that re-shops sees fiber at $45, 31% below list. The −2.5 elasticity was set from ±$5 changes
  around $65, so a $20 cut is an extrapolation. The logit model also has no ceiling on how
  many households a deep discount can pull in early.
- **No limit on how fast customers can be connected.** About 13% of households re-shop each
  month, and anyone who picks fiber is connected that month. Real launches are limited by
  install crews, marketing reach and the build itself (homes are passed gradually, not all on
  day 1). Those limits cap year-1 adds, and the model leaves them out.
- **The benchmarks are averages over launches, many with promos.** A typical launch includes
  some promotional pricing, so a $45-for-a-year offer on top of a calibrated baseline counts
  part of that promo effect twice.

**What it means for the finding:** the promo's early customer gain, and with it its margin
lead, is probably **overstated**. The direction (promo beats a permanent cut) holds at every
elasticity. The size (+27%) is an upper-end estimate. A monthly cap on installs, or a
marketing-reach ramp in year 1, would be the next model change to test it.
