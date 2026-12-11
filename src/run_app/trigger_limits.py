"""The limits of the health suggestions and the job's hour, in one place. The Adjustments page
shows the suggestion limits. A run starts no adjustment."""

MORNING_HOUR = 6
"""The hour each morning from which the job ends the waiting proposals whose first day has
come."""
SUGGESTION_DAYS = 3
"""A health signal causes a suggestion when it is outside its normal range, on its poor side, on
this many days in a row, today last."""
SUGGESTION_SHORTER_SHARE = 0.7
"""When an easy run breaks a guardrail, the suggested hard session keeps this share of its
distance."""
