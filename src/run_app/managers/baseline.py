from collections.abc import Callable
from dataclasses import astuple
from datetime import date
from typing import Protocol

from run_app.baseline import first_chart_day, propose_baseline
from run_app.errors import InvalidBaselineError
from run_app.models import Activity, Baseline, BaselineCorrections


class ActivityHistory(Protocol):
    def list(self, since: date | None = None) -> list[Activity]:
        """Return the activities that started on or after `since`."""
        ...


class BaselineStore(Protocol):
    def load_baseline(self) -> BaselineCorrections | None:
        """Return the saved corrections, or None before the first save."""
        ...

    def save_baseline(self, corrections: BaselineCorrections) -> None:
        """Save the corrections in place of the earlier ones."""
        ...


class BaselineManager:
    """Propose the baseline from the runs in Garmin history, and keep the runner's corrections."""

    def __init__(
        self,
        activities: ActivityHistory,
        store: BaselineStore,
        today: Callable[[], date],
    ) -> None:
        self._activities = activities
        self._store = store
        self._today = today

    def baseline(self) -> Baseline:
        today = self._today()
        proposed = propose_baseline(self._activities.list(since=first_chart_day(today)), today)
        return Baseline(proposed, self._store.load_baseline() or BaselineCorrections())

    def save_corrections(self, corrections: BaselineCorrections) -> Baseline:
        """Save the corrections. With no proposal, the runner must enter each value."""
        proposed = self.baseline().proposed
        if proposed.proposal is None and None in astuple(corrections):
            msg = "Enter each value. Garmin has fewer than 4 weeks of your runs."
            raise InvalidBaselineError(msg)
        self._store.save_baseline(corrections)
        return Baseline(proposed, corrections)
