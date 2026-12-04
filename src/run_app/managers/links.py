import threading
from collections.abc import Callable, Sequence
from datetime import date
from typing import Protocol

from run_app.links import link_sessions
from run_app.models import Activity, LiftingSession, Plan, RunSession, SessionState


class LinkStore(Protocol):
    def active(self) -> Plan | None: ...

    def save_links(
        self, plan_id: int, runs: Sequence[RunSession], lifts: Sequence[LiftingSession]
    ) -> None:
        """Store the linked activity and the state of each session, by its id. Only the active
        plan changes, and a lift with a hand mark stays completed."""
        ...


class ActivityList(Protocol):
    def list(self, since: date | None = None) -> list[Activity]: ...


class LinkManager:
    """Link the activities to the sessions of the active plan, again from the start each time.

    So a second run writes nothing, and a run after downtime or a late upload catches up.
    """

    def __init__(
        self, plans: LinkStore, activities: ActivityList, *, today: Callable[[], date]
    ) -> None:
        self._plans = plans
        self._activities = activities
        self._today = today
        self._lock = threading.Lock()

    def link(self) -> None:
        """Store the links and states of the sessions that changed. With none, write nothing."""
        with self._lock:
            plan = self._plans.active()
            if plan is None:
                return
            activities = self._activities.list(since=plan.starts_on)
            runs, lifts = link_sessions(plan.sessions, plan.lifts, activities, self._today())
            changed_runs = [
                n for o, n in zip(plan.sessions, runs, strict=True) if _key(o) != _key(n)
            ]
            changed_lifts = [
                n for o, n in zip(plan.lifts, lifts, strict=True) if _key(o) != _key(n)
            ]
            if changed_runs or changed_lifts:
                self._plans.save_links(plan.id, changed_runs, changed_lifts)


def _key(session: RunSession | LiftingSession) -> tuple[int | None, SessionState]:
    return (None if session.activity is None else session.activity.garmin_id, session.state)
