# Policy comparison: nearest hospital (baseline) vs nearest capable hospital (ours)

N = 500 simulated crashes over 60 days, seed 20261219, 2 ambulances (busy while serving: scene + transport + handover + return). Placement: UNIFORM along the corridor (data/crash_zones.json not present yet).

Times are minutes from the crash (first alarm) to arrival at a hospital that can treat the injury (**definitive care**, including the handling delay and second leg of any transfer). Both policies see the same crashes, the same ambulance fleet and use the engine's own ETA, ranking and transfer code.

**Main metric: paired per-crash difference, baseline minus ours** (positive = ours reaches definitive care sooner for that crash). For each comparison: median and 90th percentile of the per-crash differences (p10 shown for the downside), and the share of crashes where ours is faster / equal (within 0.5 min) / slower. The difference of the two medians is kept only as a secondary line, because it can move when no single crash changes much.

**E3 modes** (what happens when crash-to-arrival at a capable hospital would exceed 60 min and there is no air ambulance):
- `drafted`: the current table, always stabilise at the nearest hospital, then transfer.
- `unstable_only` (ASSUMED rule, pending clinician review): stabilise first only if unresponsive = yes AND (major bleeding OR trapped); otherwise go direct. In this comparison the patient's state is sampled per need with ASSUMED probabilities {'head': 0.45, 'trauma': 0.4, 'ortho': 0.05, 'burns': 0.25, 'minor': 0.0}.
- `off`: always go direct to the nearest capable hospital; E3 only flags an air ambulance when one is available (none here).
When no hospital in the data can meet the need, every mode goes to the nearest hospital.

## Headline: crashes whose nearest hospital cannot treat the injury (target 0.5, handling delay 40 min)

This is the only group where the policies can differ by design.

| E3 mode | crashes in group | median diff | p90 diff | p10 diff | faster / equal / slower | ours needs a 2nd transfer | within 60 min, baseline / ours |
|---|---|---|---|---|---|---|---|
| drafted | 185 | +0 | +59 | +0 | 43% / 52% / 4% | 58% | 0% / 42% |
| unstable_only | 185 | +48 | +59 | +0 | 79% / 17% / 4% | 21% | 0% / 43% |
| off | 185 | +48 | +60 | +42 | 98% / 0% / 2% | 0% | 0% / 43% |

Secondary (difference of medians, NOT a per-crash saving): drafted +0 min; unstable_only +47 min; off +50 min.

## All crashes (target 0.5, handling delay 40 min)

| E3 mode | median diff | p90 diff | p10 diff | faster / equal / slower | ours needs a 2nd transfer | within 60 min, baseline / ours | diff of medians (secondary) |
|---|---|---|---|---|---|---|---|
| drafted | +0 | +52 | -3 | 17% / 68% / 15% | 21% | 45% / 61% | +23 |
| unstable_only | +0 | +57 | -4 | 31% / 49% / 20% | 8% | 45% / 60% | +23 |
| off | +0 | +57 | -4 | 38% / 41% / 21% | 0% | 45% / 59% | +23 |

## Crashes whose nearest hospital CAN treat (target 0.5, delay 40): the knock-on cost

Both policies normally pick the same hospital here, so any difference is a side effect: a different hospital inside the 5 min near-tie band, or ambulances kept busy longer by other crashes' longer direct trips, so this crash waits for an ambulance.

| E3 mode | n | median diff | p90 diff | p10 diff | faster / equal / slower | crashes that waited for an ambulance, baseline / ours |
|---|---|---|---|---|---|---|
| drafted | 315 | +0 | +0 | -3 | 1% / 77% / 22% | 19% / 20% |
| unstable_only | 315 | +0 | +0 | -8 | 2% / 68% / 30% | 19% / 20% |
| off | 315 | +0 | +0 | -13 | 3% / 65% / 32% | 19% / 21% |

## Full sweep: E3 mode x nearest-lacks share x handling delay

Group = crashes whose nearest hospital cannot treat. Differences are baseline minus ours, minutes.

| E3 mode | lacks | delay | n | median diff | p90 diff | p10 diff | faster / equal / slower | diff of medians (secondary) | all crashes: median diff / faster / slower |
|---|---|---|---|---|---|---|---|---|---|
| drafted | 0.3 | 20 | 103 | +0 | +39 | +0 | 45% / 51% / 4% | +1 | +0 / 10% / 18% |
| drafted | 0.3 | 40 | 103 | +0 | +59 | +0 | 45% / 51% / 4% | +1 | +0 / 10% / 18% |
| drafted | 0.3 | 60 | 103 | +0 | +79 | +0 | 45% / 51% / 4% | +1 | +0 / 10% / 18% |
| drafted | 0.5 | 20 | 185 | +0 | +39 | +0 | 43% / 52% / 4% | +0 | +0 / 17% / 15% |
| drafted | 0.5 | 40 | 185 | +0 | +59 | +0 | 43% / 52% / 4% | +0 | +0 / 17% / 15% |
| drafted | 0.5 | 60 | 185 | +0 | +79 | +0 | 43% / 52% / 4% | +0 | +0 / 17% / 15% |
| drafted | 0.7 | 20 | 269 | +0 | +39 | +0 | 44% / 51% / 6% | +0 | +0 / 24% / 14% |
| drafted | 0.7 | 40 | 269 | +0 | +59 | +0 | 44% / 51% / 6% | +0 | +0 / 24% / 14% |
| drafted | 0.7 | 60 | 269 | +0 | +79 | +0 | 44% / 51% / 6% | +0 | +0 / 24% / 14% |
| drafted | 0.677 (ref) | 40 | 255 | +0 | +59 | +0 | 43% / 51% / 6% | +1 | +0 / 23% / 14% |
| unstable_only | 0.3 | 20 | 103 | +28 | +39 | +0 | 80% / 16% / 5% | +29 | +0 / 18% / 23% |
| unstable_only | 0.3 | 40 | 103 | +48 | +59 | +0 | 82% / 16% / 3% | +49 | +0 / 19% / 22% |
| unstable_only | 0.3 | 60 | 103 | +68 | +79 | +0 | 82% / 16% / 3% | +69 | +0 / 19% / 22% |
| unstable_only | 0.5 | 20 | 185 | +28 | +39 | +0 | 77% / 17% / 6% | +27 | +0 / 30% / 21% |
| unstable_only | 0.5 | 40 | 185 | +48 | +59 | +0 | 79% / 17% / 4% | +47 | +0 / 31% / 20% |
| unstable_only | 0.5 | 60 | 185 | +68 | +79 | +0 | 81% / 17% / 3% | +67 | +0 / 31% / 20% |
| unstable_only | 0.7 | 20 | 269 | +28 | +39 | +0 | 76% / 15% / 9% | +26 | +0 / 42% / 19% |
| unstable_only | 0.7 | 40 | 269 | +48 | +59 | +0 | 78% / 15% / 7% | +46 | +0 / 44% / 18% |
| unstable_only | 0.7 | 60 | 269 | +67 | +79 | +0 | 80% / 15% / 6% | +66 | +0 / 44% / 17% |
| unstable_only | 0.677 (ref) | 40 | 255 | +46 | +59 | +0 | 78% / 16% / 6% | +47 | +0 / 41% / 18% |
| off | 0.3 | 20 | 103 | +30 | +39 | +22 | 97% / 0% / 3% | +30 | +0 / 22% / 23% |
| off | 0.3 | 40 | 103 | +50 | +59 | +42 | 100% / 0% / 0% | +50 | +0 / 22% / 23% |
| off | 0.3 | 60 | 103 | +70 | +79 | +62 | 100% / 0% / 0% | +70 | +0 / 22% / 23% |
| off | 0.5 | 20 | 185 | +28 | +40 | +22 | 95% / 1% / 4% | +30 | +0 / 37% / 22% |
| off | 0.5 | 40 | 185 | +48 | +60 | +42 | 98% / 0% / 2% | +50 | +0 / 38% / 21% |
| off | 0.5 | 60 | 185 | +68 | +80 | +62 | 100% / 0% / 0% | +70 | +0 / 39% / 20% |
| off | 0.7 | 20 | 269 | +28 | +39 | +16 | 93% / 0% / 7% | +30 | +13 / 52% / 19% |
| off | 0.7 | 40 | 269 | +48 | +59 | +36 | 97% / 0% / 3% | +50 | +29 / 54% / 17% |
| off | 0.7 | 60 | 269 | +68 | +79 | +56 | 99% / 0% / 1% | +70 | +46 / 55% / 16% |
| off | 0.677 (ref) | 40 | 255 | +48 | +59 | +36 | 96% / 0% / 4% | +51 | +5 / 50% / 18% |

## Why `drafted` still has second transfers (target 0.5, delay 40)

| cause | crashes | share of all crashes |
|---|---|---|
| E3: capable hospital known but crash-to-arrival would exceed 60 min | 107 | 21.4% |

These are the E3 rule as drafted (not a code bug). Going straight to the capable hospital would have been faster in 100% of those 107 crashes (median 48 min), which is why the `unstable_only` and `off` modes are compared. In the group where the nearest hospital already meets the need, 72 of 315 crashes differ by more than 0.5 min: 50 because ours chose another hospital inside the 5 min near-tie band, the rest because the policies keep ambulances busy for different times, so a later crash can wait under one policy and not the other.

## Caution on `off` and `unstable_only`

This model counts only minutes to definitive care. It gives no value to stabilising a patient who might not survive a long unmonitored drive, which is the clinical reason for E3. So `off` looks best here by construction. The choice between modes is a clinical decision; these numbers show the time cost of each, nothing more.

## Realism notes

- Realised share of crashes whose nearest hospital lacks the need at target 0.5: 0.37.
- Crashes that waited for a free ambulance (baseline, target 0.5, delay 40): 18.6%. No 108 back-up in this comparison.
- Crashes where no hospital in the data meets the need: 0.0% (excluded from paired differences).
- 0.677 is the referral share reported for a Puducherry tertiary centre (JEHP 2021, as cited in the brief). A reference point, not a calibrated target.

## Assumptions (all ASSUMED unless stated)

- Speeds, turn time, load/handover: `src/config.py`. Accept delay 1 min; load 6.0 min; handover 5.0 min; tau 5.0 min; E3 limit 60.0 min; no air ambulance.
- Collision mix {'rear_end': 0.38, 'side': 0.16, 'head_on': 0.14, 'run_off': 0.12, 'rollover': 0.08, 'pedestrian': 0.12}; need mix {'head': 0.3, 'trauma': 0.35, 'ortho': 0.15, 'burns': 0.05, 'minor': 0.15}; unstable probability per need {'head': 0.45, 'trauma': 0.4, 'ortho': 0.05, 'burns': 0.25, 'minor': 0.0}; hour weights favour 18:00-21:00. MoRTH 2025 shares not entered.
- Hospital capabilities and unit sites are ASSUMED (OSM names and coordinates are real). The nearest-lacks share is a sensitivity parameter, not a measurement.

Runtime: 6 s.
