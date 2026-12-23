from collections import Counter
from collections.abc import Callable
from dataclasses import replace
from datetime import date, datetime, timedelta
from typing import Protocol

from run_app.errors import (
    ClaudeNotLoggedInError,
    ClaudeUnavailableError,
    InvalidHandMarkError,
    InvalidProposalError,
    LiftNotChangeableError,
    LiftRebuildFailedError,
    MissingPlanInputError,
    SessionNotFoundError,
)
from run_app.guardrails import HARD_RUNS, check
from run_app.links import lift_state, mobility_state
from run_app.managers.originals import NO_ORIGINALS, OriginalSource, with_originals
from run_app.managers.plans import (
    NO_DISRUPTIONS,
    DisruptionSource,
    PaceZoneSource,
    SettingsSource,
    gear_names,
    home_exercises,
    stored_context,
)
from run_app.models import (
    EquipmentProfile,
    Exercise,
    Guardrail,
    GuardrailFailure,
    HandMark,
    LiftingSession,
    LiftRequest,
    MobilitySession,
    Plan,
    Plans,
    PlanState,
    Proposal,
    RunType,
    SessionState,
)
from run_app.niggles import niggled
from run_app.recovery import optional_through

MAX_LIFT_TRIES = 2
"""The most calls to Claude for one rebuild of a lifting session (ADR 2)."""
MAX_MARK_MIN = 300
"""The longest duration of a hand mark, in minutes."""


class LiftProposer(Protocol):
    def propose_lift(self, request: LiftRequest) -> LiftingSession:
        """Ask Claude to rebuild one lifting session. The date, id and state stay.

        Raise `InvalidProposalError` when the answer does not fit the schema,
        `ClaudeNotLoggedInError` when the CLI has no login, and `ClaudeUnavailableError` when
        Claude cannot answer.
        """
        ...


class LiftStore(Protocol):
    def active(self) -> Plan | None: ...

    def pending(self) -> Plan | None: ...

    def plan_of_session(self, session_id: int) -> Plan | None: ...

    def save_lift(self, lift: LiftingSession) -> LiftingSession:
        """Store the lifting session in place of the one with its id. The date stays."""
        ...

    def add_rebuild(self, session_id: int, tries: int, at: datetime) -> None: ...

    def save_mobility(self, mobility: MobilitySession) -> MobilitySession:
        """Store the state and hand mark of the mobility session with its id."""
        ...


SKIPPED = "This lifting session is skipped for a disruption."


class LiftManager:
    """Change one lifting session: switch its equipment profile, or mark it by hand.

    A switch rebuilds the exercises with Claude, at most `MAX_LIFT_TRIES` tries. The rebuilt
    session replaces the old one only when the plan breaks no guardrail that it did not break
    before. It needs no approval, and nothing else in the plan changes.
    """

    def __init__(  # noqa: PLR0913 - a switch reads from each of them
        self,
        proposer: LiftProposer,
        plans: LiftStore,
        *,
        zones: PaceZoneSource,
        settings: SettingsSource,
        today: Callable[[], date],
        now: Callable[[], datetime],
        disruptions: DisruptionSource = NO_DISRUPTIONS,
        originals: OriginalSource = NO_ORIGINALS,
    ) -> None:
        self._proposer = proposer
        self._plans = plans
        self._zones = zones
        self._settings = settings
        self._today = today
        self._now = now
        self._disruptions = disruptions
        self._originals = originals

    def plans(self) -> Plans:
        return with_originals(Plans(self._plans.active(), self._plans.pending()), self._originals)

    def switch_profile(self, session_id: int, profile: EquipmentProfile) -> Plans:
        """Rebuild the exercises of a planned lifting session, from today on, for the profile.

        The plan must be active or pending. Raise `LiftRebuildFailedError` when no try passes:
        the session stays as it was.
        """
        plan, lift = self._find(session_id)
        if plan.state not in {PlanState.ACTIVE, PlanState.PENDING}:
            msg = "This lifting session is not in the active or the new plan."
            raise LiftNotChangeableError(msg)
        if lift.state is SessionState.SKIPPED:
            raise LiftNotChangeableError(SKIPPED)
        if lift.state is not SessionState.PLANNED:
            msg = "This lifting session is completed. Undo the mark first."
            raise LiftNotChangeableError(msg)
        if lift.on < self._today():
            msg = "This lifting session is in the past."
            raise LiftNotChangeableError(msg)
        if lift.profile == profile:
            return self.plans()
        self._rebuild(session_id, plan, lift, profile)
        return self.plans()

    def mark(self, session_id: int, minutes: int) -> Plans:
        """Complete a planned or missed lifting session of the active plan by the runner's hand
        mark."""
        if not 1 <= minutes <= MAX_MARK_MIN:
            msg = f"Enter a duration of 1 to {MAX_MARK_MIN} min."
            raise InvalidHandMarkError(msg)
        lift = self._in_active(session_id)
        if lift.state not in {SessionState.PLANNED, SessionState.MISSED}:
            msg = "This lifting session is already completed."
            raise LiftNotChangeableError(msg)
        mark = HandMark(minutes, self._now())
        self._plans.save_lift(replace(lift, state=SessionState.COMPLETED, mark=mark))
        return self.plans()

    def unmark(self, session_id: int) -> Plans:
        """Undo the hand mark. A linked session stays completed, a past one is missed, and
        another is planned again."""
        lift = self._in_active(session_id)
        if lift.mark is None:
            msg = "This lifting session has no hand mark."
            raise LiftNotChangeableError(msg)
        unmarked = replace(lift, mark=None)
        unmarked = replace(unmarked, state=lift_state(unmarked, self._today()))
        # A lift planned again holds the limits of the open niggles, as any planned lift.
        zones, unit = self._zones.current(), self._settings.units().distance
        niggles = self._disruptions.niggles()
        self._plans.save_lift(
            unmarked if zones is None else niggled(unmarked, niggles, zones, unit)
        )
        return self.plans()

    def mark_mobility(self, session_id: int) -> Plans:
        """Complete a mobility session of the active plan by the runner's hand mark, with its
        planned minutes. A skipped or missed session can still be done."""
        _, mobility = self._mobility_in_active(session_id)
        if mobility.state is SessionState.COMPLETED:
            msg = "This mobility session is already done."
            raise LiftNotChangeableError(msg)
        mark = HandMark(mobility.minutes, self._now())
        self._plans.save_mobility(replace(mobility, state=SessionState.COMPLETED, mark=mark))
        return self.plans()

    def unmark_mobility(self, session_id: int) -> Plans:
        """Undo the hand mark. A past session of week 1 of a recovery block is skipped, another
        past one is missed, and one from today on is planned again."""
        plan, mobility = self._mobility_in_active(session_id)
        if mobility.mark is None:
            msg = "This mobility session has no hand mark."
            raise LiftNotChangeableError(msg)
        unmarked = replace(mobility, mark=None)
        state = mobility_state(unmarked, self._today(), optional_through(plan))
        self._plans.save_mobility(replace(unmarked, state=state))
        return self.plans()

    def _mobility_in_active(self, session_id: int) -> tuple[Plan, MobilitySession]:
        """The active plan and its mobility session with the id. Another session is not one."""
        plan = self._plans.plan_of_session(session_id)
        mobility = (
            None if plan is None else next((m for m in plan.mobility if m.id == session_id), None)
        )
        if plan is None or mobility is None:
            raise SessionNotFoundError
        if plan.state is not PlanState.ACTIVE:
            msg = "Only a session of the active plan can be marked."
            raise LiftNotChangeableError(msg)
        return plan, mobility

    def _find(self, session_id: int) -> tuple[Plan, LiftingSession]:
        """The plan and the lifting session with the id. A run session is not one."""
        plan = self._plans.plan_of_session(session_id)
        lift = None if plan is None else next((s for s in plan.lifts if s.id == session_id), None)
        if plan is None or lift is None:
            raise SessionNotFoundError
        return plan, lift

    def _in_active(self, session_id: int) -> LiftingSession:
        plan, lift = self._find(session_id)
        if plan.state is not PlanState.ACTIVE:
            msg = "Only a lifting session of the active plan can be marked."
            raise LiftNotChangeableError(msg)
        return lift

    def _rebuild(
        self, session_id: int, plan: Plan, lift: LiftingSession, profile: EquipmentProfile
    ) -> None:
        zones = self._zones.current()
        if zones is None:
            msg = "Log a race or time trial first. Your pace zones come from it."
            raise MissingPlanInputError(msg)
        settings = self._settings
        context = stored_context(
            settings,
            plan,
            zones,
            disruptions=self._disruptions.disruptions(),
            niggles=self._disruptions.niggles(),
        )
        before = Counter(check(_proposal(plan, lift), context))
        request = LiftRequest(
            lift,
            profile,
            self._exercises(profile),
            gear_names(settings.home_gym()),
            sets=sum(e.sets for e in lift.exercises),
            heavy_legs=_heavy_legs_allowed(plan, lift.on),
            max_session_min=context.template.max_session_min,
            weight=settings.units().weight,
            rest_timers=settings.rest_timers(),
        )
        failures: tuple[GuardrailFailure, ...] = ()
        for tries in range(1, MAX_LIFT_TRIES + 1):
            try:
                answer = self._proposer.propose_lift(request)
            except InvalidProposalError as error:
                failures = (GuardrailFailure(Guardrail.PROPOSAL_SHAPE, str(error)),)
            except (ClaudeNotLoggedInError, ClaudeUnavailableError):
                self._plans.add_rebuild(session_id, tries, self._now())
                raise
            else:
                rebuilt = replace(answer, on=lift.on, id=session_id, profile=profile)
                # Code removes the exercises that an open niggle rules out.
                rebuilt = niggled(rebuilt, context.niggles, zones, settings.units().distance)
                after = Counter(check(_proposal(plan, rebuilt), context))
                failures = tuple((after - before).elements())
                if not failures:
                    self._plans.add_rebuild(session_id, tries, self._now())
                    # The runner may have marked the session while Claude answered.
                    state = self._find(session_id)[1].state
                    if state is SessionState.SKIPPED:
                        raise LiftNotChangeableError(SKIPPED)
                    if state is not SessionState.PLANNED:
                        msg = "This lifting session was completed during the rebuild."
                        raise LiftNotChangeableError(msg)
                    self._plans.save_lift(rebuilt)
                    return
                request = replace(request, previous=rebuilt)
            request = replace(request, failures=failures)
        self._plans.add_rebuild(session_id, MAX_LIFT_TRIES, self._now())
        raise LiftRebuildFailedError(MAX_LIFT_TRIES, failures)

    def _exercises(self, profile: EquipmentProfile) -> tuple[Exercise, ...]:
        if profile == EquipmentProfile.GYM:
            return tuple(self._settings.gym_exercises())
        return home_exercises(self._settings)


def _proposal(plan: Plan, lift: LiftingSession) -> Proposal:
    """The plan with the lifting session in place of the one with its id."""
    lifts = tuple(lift if old.id == lift.id else old for old in plan.lifts)
    return Proposal(plan.weeks, plan.sessions, lifts)


def _heavy_legs_allowed(plan: Plan, on: date) -> bool:
    """Heavy legs is allowed when the next day holds no hard session and no long run."""
    next_day = on + timedelta(days=1)
    return all(
        s.run_type not in HARD_RUNS | {RunType.LONG} for s in plan.sessions if s.on == next_day
    )
