"""The limits of the health suggestions, the job's hour and the fitness trend, in one place.
The Adjustments page shows the suggestion limits. A run starts no adjustment."""

MORNING_HOUR = 6
"""The hour each morning from which the job ends the waiting proposals whose first day has
come."""
SUGGESTION_DAYS = 3
"""A health signal causes a suggestion when it is outside its normal range, on its poor side, on
this many days in a row, today last."""
SUGGESTION_SHORTER_SHARE = 0.7
"""When an easy run breaks a guardrail, the suggested hard session keeps this share of its
distance."""

TREND_WEEKS = 6
"""The fitness trend reads the runs of this many weeks up to the reviewed Sunday, and the level
of a kind of run comes from this many weeks up to the result."""
TREND_MIN_RUNS = 6
"""A fitness trend needs at least this many runs in its weeks."""
TREND_MIN_WEEKS = 3
"""The runs of a fitness trend fall in at least this many weeks, so that 2 or 3 runs never
move the paces."""
TREND_LEVEL_RUNS = 3
"""The level of a kind of run at the result needs this many runs; with fewer before the result,
it comes from this many runs after it."""
TREND_SHARE = 0.5
"""A step moves the VDOT this share of the way to the trend."""
TREND_MAX_STEP = 1.0
"""A step moves the VDOT at most this many points up or down."""
TREND_MIN_STEP = 0.1
"""A step under this many points is no step. Steps are rounded to it."""
TREND_EASY_MIN_S = 20 * 60
"""An easy run counts in the trend from this duration."""
