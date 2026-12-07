# Plan types

A plan type is a published training plan that a plan follows. `src/run_app/plan_types.py` holds
the values below. Every value comes from the plan's own page or sheet, which the table links. No
value comes from a summary, a review or memory.

## How each value is read

- **Weekly volume:** the sum of the runs of the week, in miles. Cross-training, rest and walks do
  not count. A run given as a range (3–5 miles) counts at its midpoint. A run given in minutes
  does not count, and the plan says so below.
- **Weeks with a race:** a week with a tune-up race or the event does not count for the long run
  share, because the race is not in its total.
- **Long run share:** the highest long run ÷ weekly volume of any other week, rounded up to the
  next 1%.
- **Longest long run:** the longest long run of the plan, and how many runs reach it.
- **Taper:** the weeks that the page names as the taper. When the page names none, the weeks after
  the last week with the longest long run, the event week included.
- **Taper drop:** the highest volume ÷ volume of the week before for the taper weeks before the
  event week, rounded up to the next 1%. When it is at most 85%, the app's default, the plan type
  sets none.
- **Phases.** No source page names base, build or peak, so code derives them the same way for
  every plan type:
  - base: the weeks before the first hard session; for a plan with no hard session, half of the
    weeks before the peak
  - peak: the weeks from the first longest long run to the taper
  - build: the weeks between
- **Hard sessions:** the most in any week: pace runs, tempo runs, intervals, hills, speed and
  strength work. A tune-up race does not count.

## Limits and guidance

Code checks three values as guardrails: the long run share, the longest long run and the taper
(its weeks and its drop). The runner's own long run share and longest long run in the weekly
template win over the plan type's. The other values guide Claude.

Some values are outside what Settings lets the runner type, for example a long run share of 58%
or a longest long run of 3 mi. They stay as published: the Settings limits are for the runner's
own values, not for published plans.

## The catalog

Volumes and long runs are in miles. "Share" is the long run share, "drop" the taper drop.

### Marathon

| Plan type | Weeks | Base / build / peak / taper | Longest long run | Share | Drop | Hard sessions | Week 1 → peak volume | Source |
|---|---|---|---|---|---|---|---|---|
| Hal Higdon Novice 1 | 18 | 7 / 7 / 1 / 3 | 20 ×1 | 52% | — | 0 | 15 → 40 | [page](https://www.halhigdon.com/training-programs/marathon-training/novice-1-marathon/) |
| Hal Higdon Novice 2 | 18 | 0 / 14 / 1 / 3 | 20 ×1 | 58% | — | 1 | 19 → 36 | [page](https://www.halhigdon.com/training-programs/marathon-training/novice-2-marathon/) |
| Hal Higdon Intermediate 1 | 18 | 0 / 12 / 3 / 3 | 20 ×2 | 47% | — | 1 | 24 → 44 | [page](https://www.halhigdon.com/training-programs/marathon-training/intermediate-1-marathon/) |
| Hal Higdon Intermediate 2 | 18 | 0 / 10 / 5 / 3 | 20 ×3 | 43% | — | 1 | 26 → 50 | [page](https://www.halhigdon.com/training-programs/marathon-training/intermediate-2-marathon/) |
| Hal Higdon Advanced 1 | 18 | 0 / 10 / 5 / 3 | 20 ×3 | 44% | — | 2 | 26 → 50 | [page](https://www.halhigdon.com/training-programs/marathon-training/advanced-1-marathon/) |
| Hansons Beginner | 18 | 5 / 5 / 5 / 3 | 16 ×3 | 34% | 98% | 2 | 12 → 57.5 | [sheet](https://s3.us-central-1.wasabisys.com/hansons/Beginner_Marathon_-_new.pdf) |
| Hansons Advanced | 18 | 1 / 9 / 5 / 3 | 16 ×3 | 27% | 98% | 2 | 38 → 61.5 | [sheet](https://s3.us-central-1.wasabisys.com/hansons/Advanced_Marathon_-_new.pdf) |

Notes:

- Higdon Novice 1 says "you taper 3 weeks". Its taper weeks drop to 73% and 72%. The other Higdon
  marathon pages name no taper; their last 20 mi run is in week 15.
- Higdon Advanced 1 gives its hill repeats, tempo runs and 800s with no distance, so its weekly
  volumes leave them out and its share is high.
- Hansons names no taper. Its last 16 mi run is in week 15, so the taper is weeks 16 to 18. Week 16
  is 89% of week 15 and week 17 is 97% of week 16. Its share of 34% is week 1 (4 of 12 mi); from
  week 2 the share is at most 31%.

### Half marathon

| Plan type | Weeks | Base / build / peak / taper | Longest long run | Share | Drop | Hard sessions | Week 1 → peak volume | Source |
|---|---|---|---|---|---|---|---|---|
| Hal Higdon Novice 1 | 12 | 5 / 5 / 1 / 1 | 10 ×1 | 44% | — | 0 | 12 → 23 | [page](https://www.halhigdon.com/training-programs/half-marathon-training/novice-1-half-marathon/) |
| Hal Higdon Intermediate 1 | 12 | 1 / 9 / 1 / 1 | 12 ×1 | 40% | — | 2 | 17 → 34 | [page](https://www.halhigdon.com/training-programs/half-marathon-training/intermediate-1-half-marathon/) |
| Hansons Beginner | 18 | 4 / 5 / 7 / 2 | 12 ×4 | 40% | 90% | 2 | 10 → 47 | [sheet](https://s3.us-central-1.wasabisys.com/hansons/Beginner_Half_Marathon_-_3.15.pdf) |
| Hansons Advanced | 18 | 1 / 10 / 5 / 2 | 14 ×3 | 36% | 88% | 2 | 17 → 50 | [sheet](https://s3.us-central-1.wasabisys.com/hansons/Advanced_Half_Marathon_-_3.15.pdf) |
| Runner's World Break 1:30 | 10 | 0 / 6 / 2 / 2 | 16 ×1 | 39% | 96% | 2 | 27.5 → 41 | [sheet](https://hmg-prod.s3.amazonaws.com/files/rw-halfmarathon-break130-3-1546614068.pdf) |

Notes:

- Higdon Novice 1 says "after a brief taper", and Intermediate 1 says "you taper a week".
- The Hansons shares of 40% and 36% are week 1 (4 of 10 mi, 6 of 17 mi). From week 2 they are at
  most 29%.
- Runner's World gives many runs as ranges, so its volumes are midpoints. Week 8 says it is "the
  final buildup of mileage and intensity before the taper", so the taper is weeks 9 and 10. The
  plan is "for runners who have averaged 30 miles per week or more for at least six months".

### 10K

| Plan type | Weeks | Base / build / peak / taper | Longest long run | Share | Drop | Hard sessions | Week 1 → peak volume | Source |
|---|---|---|---|---|---|---|---|---|
| Hal Higdon Novice | 8 | 3 / 3 / 1 / 1 | 5.5 ×1 | 53% | — | 0 | 7.5 → 10.5 | [page](https://www.halhigdon.com/training-programs/10k-training/novice-10k/) |
| Hal Higdon Intermediate | 8 | 0 / 6 / 1 / 1 | 8 ×1 | 39% | — | 1 | 13 → 21 | [page](https://www.halhigdon.com/training-programs/10k-training/intermediate-10k/) |

Note: Higdon Intermediate gives its tempo runs in minutes, so its weekly volumes leave them out.

### 5K

| Plan type | Weeks | Base / build / peak / taper | Longest long run | Share | Drop | Hard sessions | Week 1 → peak volume | Source |
|---|---|---|---|---|---|---|---|---|
| Hal Higdon Novice | 8 | 3 / 3 / 1 / 1 | 3 ×1 | 38% | — | 0 | 4.5 → 8 | [page](https://www.halhigdon.com/training-programs/5k-training/novice-5k/) |
| Hal Higdon Intermediate | 8 | 0 / 5 / 2 / 1 | 7 ×2 | 39% | — | 2 | 14 → 18 | [page](https://www.halhigdon.com/training-programs/5k-training/intermediate-5k/) |

Note: Higdon Novice leaves out its Sunday walks, which it gives in minutes.

## Waiting

These plans are not in the catalog yet. Each one lacks a value from a first-party source.

| Plan | Missing |
|---|---|
| Pfitzinger 18/55 and 18/70 (*Advanced Marathoning*) | the weekly volumes and long runs of each week, for the long run share; only secondary sources were read |
| Daniels 2Q marathon, Daniels half, Daniels 5K–10K (*Daniels' Running Formula*) | the long run distances and weekly volumes; the secondary sources disagree on weeks between editions |
| Nike Run Club Half (14 weeks) and 10K (8 weeks) | the weekly volume: runs are given in minutes and in distance, so no long run share |
| Hansons Couch Potato to 10K (20 weeks) | the long run and weekly volume in distance: it gives walk and jog minutes |
| Pfitzinger *Faster Road Racing*, McMillan, FIRST, Hansons book plans | not read |
