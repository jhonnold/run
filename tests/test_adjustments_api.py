from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from run_app.adapters.db import (
    SqlAdjustmentStore,
    SqlDisruptionStore,
    SqlPlanBuildStore,
    SqlPlanStore,
)
from run_app.api.weekly_review import weekly_review_job_on
from run_app.app import build_app
from run_app.models import (
    AdjustedSession,
    AdjustmentKind,
    AdjustmentStatus,
    BuildState,
    Disruption,
    DisruptionMode,
    Guardrail,
    GuardrailFailure,
    HeartRateCheck,
    Proposal,
    SessionCheck,
    Trigger,
    TriggerKind,
)
from run_app.weekly_review import reviewed_monday
from tests.plans import HALF, STARTS_ON, day, design_plan

REASON = "Moved Thursday's easy run to Friday after the missed threshold run."


def test_the_log_names_the_trigger_the_reason_and_the_sessions_changed(
    migrated_engine: Engine,
) -> None:
    """The app's own manager reads the log, so the times are relative to the real now."""
    now = datetime.now(UTC)
    builds, plans = SqlPlanBuildStore(migrated_engine), SqlPlanStore(migrated_engine)
    build = builds.start(HALF, now)
    builds.add_try(build.id, ())
    builds.finish(build.id, BuildState.READY, now)
    plan = plans.approve(plans.add_pending(build.id, design_plan(), STARTS_ON, 0, now).id, now)
    store = SqlAdjustmentStore(migrated_engine)
    # An old adjustment's calls are not this week's.
    old = store.start(
        Trigger(TriggerKind.MISSED, "missed:old", plan.sessions[0]),
        plan.id,
        now - timedelta(days=8),
    )
    assert old is not None
    store.add_try(old, ())
    # A run with a high heart rate: 3 failed tries.
    heart_rate = HeartRateCheck(158, 151, 7, 5, fired=True)
    check = SessionCheck(partial=False, pace=None, heart_rate=heart_rate)
    hot = Trigger(TriggerKind.HEART_RATE, "activity:7", plan.sessions[0], check)
    failed = store.start(hot, plan.id, now)
    assert failed is not None
    days = GuardrailFailure(Guardrail.HARD_DAYS, "Hard days on 2026-12-09 and 2026-12-10.", 1)
    for _ in range(3):
        store.add_try(failed, [days])
    store.finish(failed, AdjustmentStatus.FAILED, "No valid adjustment after 3 tries.")
    ski = SqlDisruptionStore(migrated_engine).save_row(
        Disruption(day(3, 0), day(3, 4), DisruptionMode.OFF, None, "Ski"), now
    )
    # A missed threshold run: Thursday's easy run moves to Friday.
    later = now + timedelta(minutes=1)
    applied = store.start(Trigger(TriggerKind.MISSED, "missed:t", plan.sessions[1]), plan.id, later)
    assert applied is not None
    store.add_try(applied, ())
    thursday = plan.sessions[2]
    moved = AdjustedSession(thursday, replace(thursday, on=day(1, 4)))
    store.apply(applied, plan.id, [moved], AdjustmentKind.MINOR, REASON)
    # An older row as a move by hand: no key, no facts and no call to Claude.
    hand = store.start(
        Trigger(TriggerKind.PACE, "activity:hand", thursday), plan.id, now - timedelta(days=9)
    )
    assert hand is not None
    # The old row as a weekly review, whose facts hold the counts of its week.
    with migrated_engine.begin() as connection:
        connection.execute(
            text(
                "UPDATE adjustment SET trigger = 'weekly_review', trigger_facts = "
                "json_set(trigger_facts, '$.sessions', 6, '$.completed', 4) WHERE id = :id"
            ),
            {"id": old},
        )
        connection.execute(
            text(
                "UPDATE adjustment SET trigger = 'hand_move', trigger_key = NULL, "
                "trigger_facts = NULL WHERE id = :id"
            ),
            {"id": hand},
        )
        # The failed row's facts were stored before the counts existed. It names the disruption.
        connection.execute(
            text(
                "UPDATE adjustment SET disruption_id = :d, trigger_facts = "
                "json_remove(trigger_facts, '$.sessions', '$.completed') WHERE id = :id"
            ),
            {"d": ski.id, "id": failed},
        )

    with TestClient(build_app()) as client:
        body = client.get("/api/adjustments").json()

    first, second, review, by_hand = body["adjustments"]
    assert first == {
        "id": applied,
        "at": later.isoformat().replace("+00:00", "Z"),
        "kind": "minor",
        "trigger": "missed",
        "trigger_on": "2026-12-09",
        "trigger_run_type": "threshold",
        "facts": {
            "planned_m": plan.sessions[1].distance_m,
            "done_m": None,
            "pace": None,
            "heart_rate": None,
            "sessions": None,
            "completed": None,
        },
        "status": "applied",
        "reason": REASON,
        "tries": 1,
        "sessions_changed": 1,
        "changes": [
            {
                "before": {
                    "id": thursday.id,
                    "on": "2026-12-10",
                    "kind": "run",
                    "run_type": "easy",
                    "description": thursday.description,
                    "distance_m": thursday.distance_m,
                    "state": "planned",
                    "manual_link": False,
                },
                "after": {
                    "id": thursday.id,
                    "on": "2026-12-11",
                    "kind": "run",
                    "run_type": "easy",
                    "description": thursday.description,
                    "distance_m": thursday.distance_m,
                    "state": "planned",
                    "manual_link": False,
                },
            }
        ],
        "failures": [],
        "weeks": [],
        "rules": [],
        "note": None,
        "follows_id": None,
        "reject_note": None,
        "expires_on": None,
        "undoes_id": None,
        "undoable": True,
        "disruption": None,
    }
    # A failed row has no kind, no change, and the guardrails of each try.
    assert (second["kind"], second["status"], second["tries"]) == (None, "failed", 3)
    assert (second["undoable"], second["undoes_id"]) == (False, None)
    assert second["reason"] == "No valid adjustment after 3 tries."
    assert (second["sessions_changed"], second["changes"]) == (0, [])
    assert (second["facts"]["sessions"], second["facts"]["completed"]) == (None, None)
    assert second["facts"]["heart_rate"] == {
        "average_bpm": 158,
        "ceiling_bpm": 151,
        "over_bpm": 7,
        "limit_bpm": 5,
        "fired": True,
    }
    assert second["failures"][2] == {
        "number": 3,
        "failures": [{"guardrail": "hard_days", "detail": days.detail, "week": 1}],
    }
    assert review["trigger"] == "weekly_review"
    assert (review["facts"]["sessions"], review["facts"]["completed"]) == (6, 4)
    assert (by_hand["trigger"], by_hand["facts"], by_hand["tries"]) == ("hand_move", None, 0)
    # The calls of the last 7 days, the build's included: the number that Settings shows.
    assert body["calls_7_days"] == 5
    assert body["limits"] == {
        "disruption_proposal_min_days": 4,
        "disruption_nearby_weeks": 1,
        "suggestion_days": 3,
        "suggestion_shorter_share": 0.7,
    }
    # A row of a disruption names it, for its card and the log.
    assert second["disruption"] == {
        "starts_on": "2026-12-21",
        "ends_on": "2026-12-25",
        "mode": "off",
        "reason": "Ski",
    }


def test_a_log_that_cannot_be_read_is_unavailable(migrated_engine: Engine) -> None:
    with TestClient(build_app()) as client:
        with migrated_engine.begin() as connection:
            connection.execute(text("DROP TABLE adjustment"))
        response = client.get("/api/adjustments")
        waiting = client.get("/api/adjustments/waiting")
        approve = client.post("/api/adjustments/1/approve")
        reject = client.post("/api/adjustments/1/reject", json={})
        undo = client.post("/api/adjustments/1/undo")
        one = client.get("/api/adjustments/1")
        cancel = client.post("/api/adjustments/1/cancel")

    unavailable = {"detail": "Database unavailable"}
    for answer in (response, waiting, approve, reject, undo, one, cancel):
        assert (answer.status_code, answer.json()) == (503, unavailable)


@pytest.mark.usefixtures("migrated_engine")
@pytest.mark.parametrize("job", ["0", "1"], ids=["off", "on"])
def test_the_log_says_whether_the_job_runs(monkeypatch: pytest.MonkeyPatch, job: str) -> None:
    """No plan, so the job has nothing to check."""
    monkeypatch.setenv("RUN_ADJUST_JOB", job)
    with TestClient(build_app()) as client:
        body = client.get("/api/adjustments").json()

    assert (body["adjustments"], body["job_on"]) == ([], job == "1")


def _moved(proposal: Proposal, starts_on: date) -> Proposal:
    """The proposal with its dates moved so that week 1 starts on `starts_on`."""
    shift = starts_on - STARTS_ON
    return replace(
        proposal,
        weeks=tuple(replace(w, starts_on=w.starts_on + shift) for w in proposal.weeks),
        sessions=tuple(replace(s, on=s.on + shift) for s in proposal.sessions),
        lifts=tuple(replace(lift, on=lift.on + shift) for lift in proposal.lifts),
    )


def test_the_next_weekly_review_is_on_sunday_at_8_pm_and_waits_for_a_new_plan(
    migrated_engine: Engine,
) -> None:
    """The app's own manager reads the real time: the plan starts on the latest reviewed Monday,
    and a new plan waits for approval."""
    now = datetime.now(UTC)
    builds, plans = SqlPlanBuildStore(migrated_engine), SqlPlanStore(migrated_engine)
    app = build_app()
    # The job is off in tests; with it on, the review runs.
    app.dependency_overrides[weekly_review_job_on] = lambda: True
    with TestClient(app) as client:
        alone = client.get("/api/weekly-review").json()
        for approve in (True, False):
            build = builds.start(HALF, now)
            builds.finish(build.id, BuildState.READY, now)
            monday = reviewed_monday(datetime.now())  # noqa: DTZ005 - the review's local time
            plan = plans.add_pending(build.id, _moved(design_plan(), monday), monday, 0, now)
            if approve:
                plans.approve(plan.id, now)
        waiting = client.get("/api/weekly-review").json()

    # With no active plan, no review will run.
    assert alone["next_at"] is None
    next_at = datetime.fromisoformat(waiting["next_at"])
    assert waiting["next_at"].endswith("Z")
    local = next_at.astimezone()
    assert (local.weekday(), local.hour, local.minute) == (6, 20, 0)
    assert now < next_at <= now + timedelta(days=7)
    assert (alone["waiting_for_plan"], waiting["waiting_for_plan"]) == (False, True)
