# Fiber launch pricing: what the simulation says

**To:** Fiber leadership · **Re:** launch offer for a new overbuild market · **Basis:** FiberSim,
8 Midwest markets, 2026 launch, 60-month contribution margin (revenue − cost to serve − install
cost). Public data and published benchmarks only.

## Recommendations

1. **Launch with a promo, not a lower list price.** Customers who join in the first year pay
   $45 for their first 12 months, then $65.
   - Earns **27% more margin** than a $65 launch over 5 years and pays back in about
     **2.5 years** (month 29).
   - It is the only price move that wins whether customers are more or less price-sensitive
     than we assume (+12% to +45%).
   - **Treat +27% as an upper-end estimate.** The model connects every customer who signs up
     immediately, so year-1 penetration under the promo (24.5%) runs above industry
     benchmarks (9–19%). The direction is solid; the size should be confirmed in a pilot market.
   - **Tripwire:** the promo stops paying if more than **about 28–31%** of promo customers leave
     when it ends (17–18% if customers are less price-sensitive than assumed). Track roll-off
     churn from the first cohort, and if it heads past ~20%, shorten or end the promo.

2. **Don't cut the list price by $10 to chase share.**
   - It adds 12 points of penetration (37% vs 25% at three years) but only breaks even on
     margin after 5 years.
   - It loses 18% of margin if customers are less price-sensitive than assumed. Every existing
     customer gets the discount forever; the promo gives it once.

3. **Offer 2 Gig at the 1 Gig price, if engineering confirms it costs no more to serve.**
   - **+18% margin** (+13% to +25%), and 3 more points of penetration.
   - Charging $10 more for 2 Gig looks profitable at first but loses a quarter of subscribers,
     and stops winning if customers are price-sensitive.

4. **Plan every market case with a cable price response.**
   - A $15 cable cut at month 6 takes **6 points off penetration and 23–37% off margin**,
     more than any offer change above adds back.
   - Treat "cable cuts price" as the planning case, not the downside case.

## The numbers (all 8 markets, base assumptions)

| Option | Penetration, yr 3 / yr 5 | 5-yr margin vs $65 launch | Pays back vs $65 launch | Holds if price sensitivity is off? |
|---|---|---|---|---|
| $65 list, 1 Gig (baseline) | 25% / 31% | $76M | – | – |
| **$45 promo, first 12 months per customer** | 31% / 33% | **+27%** | month 29 | **Yes** |
| $55 list price | 37% / 45% | ±0% | month 60 | No |
| **2 Gig at $65** | 29% / 35% | **+18%** | month 21 | **Yes** |
| 2 Gig at $75 | 19% / 23% | +5% | immediately | No |
| Cable cuts $15 at month 6 | 19% / 23% | **−29%** | never | Yes (always worse) |

## What would change these answers

- **How price-sensitive customers really are.** It is the swing factor for the $10 cut and
  premium 2 Gig. A small price test in one market would settle it.
- **Roll-off churn** on the promo (tripwire above).
- **Cost to serve ($20/month) and install cost ($500)** are assumptions; finance figures should
  replace them.
- **Rural co-op markets behave differently.** Where fiber mostly replaces DSL and cable is thin
  (e.g. Stearns County, MN), take rates run well above the overbuilder benchmark.

*Explore the scenarios: [feven-fibersim.streamlit.app](https://feven-fibersim.streamlit.app). Method and caveats: README and `docs/data_notes.md`. Results are model estimates calibrated to
published industry benchmarks, not observed local take rates.*
