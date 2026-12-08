"""The limits of the triggers, in one place. The Adjustments page shows them and the prompt quotes
them. A pace limit is in seconds per kilometer; each limit itself does not fire."""

LATE_UPLOAD_HOUR = 6
"""A missed session counts from this hour on the morning after its day, so that a late upload
can still complete it. Code also checks the triggers each morning at this hour."""
LOOKBACK_DAYS = 7
"""Only sessions of the last 7 days count, so that a first start or a restart does not fire on
old history."""
EASY_FAST_LIMIT_S_PER_KM = 15
"""An easy run or long run fires when its average pace is more than this faster than the easy
zone. A slow easy run never fires."""
REP_LIMIT_S_PER_KM = 10
"""A hard session fires when its reps together are more than this off their zone, either way."""
HR_LIMIT_BPM = 5
"""An easy run or long run fires when its average heart rate is more than this over the top of
heart rate zone 3."""
SUGGESTION_DAYS = 3
"""A health signal causes a suggestion when it is outside its normal range, on its poor side, on
this many days in a row, today last."""
SUGGESTION_SHORTER_SHARE = 0.7
"""When an easy run breaks a guardrail, the suggested hard session keeps this share of its
distance."""
