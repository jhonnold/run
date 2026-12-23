from collections.abc import Iterator
from dataclasses import replace
from datetime import date

import pytest
from fastapi.testclient import TestClient

from run_app.api.adjustments import adjustment_manager
from run_app.api.disruptions import carry_manager, disruption_manager
from run_app.api.sick import NOT_SICK, sick_manager
from run_app.app import build_app
from run_app.disruptions import END_BEFORE_START
from run_app.errors import DisruptionRefusedError, PlanChangedError
from run_app.managers.carry import CARRIED
from run_app.managers.disruptions import CHANGED, PENDING
from run_app.managers.sick import SICK_CHANGED, WellAgain
from run_app.models import Disruption, DisruptionMode, PlanState
from run_app.sick import FUTURE_START, OLD_START, Ramp
from tests.plans import MILE_M, active, design_plan
from tests.test_carry import SUNDAY, TUESDAY, Carry
from tests.test_disruptions import SICK_MODE, WEEK_1, Disrupt, Sick


@pytest.fixture
def disrupt() -> Disrupt:
    return Disrupt(active(design_plan()))


class Proposals:
    """Record the proposal rows that the endpoints start in the background."""

    def __init__(self) -> None:
        self.started: list[int] = []

    def propose_near_disruption(self, adjustment_id: int) -> None:
        self.started.append(adjustment_id)


@pytest.fixture
def proposals() -> Proposals:
    return Proposals()


@pytest.fixture
def client(disrupt: Disrupt, proposals: Proposals) -> Iterator[TestClient]:
    app = build_app()
    app.dependency_overrides[disruption_manager] = lambda: disrupt.manager
    app.dependency_overrides[adjustment_manager] = lambda: proposals
    with TestClient(app) as client:
        yield client


def test_the_list_gives_each_disruption_with_its_counts_its_proposal_and_the_limits(
    client: TestClient, disrupt: Disrupt
) -> None:
    disrupt.manager.add(WEEK_1)
    # A sick entry of a later issue: open, and current until it ends.
    sick = Disruption(date(2026, 12, 1), None, DisruptionMode.SICK, 2, "Cold")
    disrupt.store.rows[2] = sick
    disrupt.store.rows[3] = Disruption(date(2026, 11, 20), date(2026, 11, 25), id=3, reason="Ski")
    disrupt.store.rows[4] = Disruption(date(2026, 12, 4), date(2026, 12, 4), id=4, reason="Day")

    listed = client.get("/api/disruptions").json()

    ended = listed["disruptions"].pop(0)
    assert (ended["id"], ended["state"], ended["days"]) == (3, "ended", 6)
    # A disruption of today alone is current, from its first day to its last.
    today = listed["disruptions"].pop(1)
    assert (today["id"], today["state"], today["days"]) == (4, "current", 1)
    lost = listed["disruptions"][1].pop("lost")
    assert listed["disruptions"] == [
        {
            "id": 2,
            "starts_on": "2026-12-01",
            "ends_on": None,
            "mode": "sick",
            "reason": "Cold",
            "revision": 1,
            "days": 4,
            "state": "current",
            "shortened": 0,
            "skipped": 0,
            "proposal": None,
            "lost": [],
            "can_carry": False,
            "carried": None,
        },
        {
            "id": 1,
            "starts_on": "2026-12-07",
            "ends_on": "2026-12-13",
            "mode": "reduced",
            "reason": "Travel",
            "revision": 1,
            "days": 7,
            "state": "upcoming",
            "shortened": 5,
            "skipped": 2,
            "proposal": {"id": 2, "status": "running", "kind": None},
            "can_carry": True,
            "carried": None,
        },
    ]
    assert [(s["on"], s["run_type"], len(s["steps"])) for s in lost] == [
        ("2026-12-09", "threshold", 3),
        ("2026-12-13", "long", 0),
    ]
    assert listed["limits"] == {
        "max_days": 28,
        "max_ahead_days": 365,
        "reason_max": 60,
        "reduced_run_max_min": 30,
        "proposal_min_days": 4,
        "nearby_weeks": 1,
        "carry_days": 3,
    }


DRAFT = {"starts_on": "2026-12-07", "ends_on": "2026-12-13", "reason": " Travel "}


def test_the_runner_adds_previews_edits_and_deletes_a_disruption(
    client: TestClient, disrupt: Disrupt, proposals: Proposals
) -> None:
    preview = client.post("/api/disruptions/preview", json=DRAFT).json()
    added = client.post("/api/disruptions", json=DRAFT)

    assert (len(preview["changes"]), preview["kept"], preview["proposes"]) == (7, [], True)
    changes = preview["changes"]
    assert (changes[0]["after"]["state"], changes[1]["after"]["run_type"]) == ("skipped", "easy")
    assert (added.status_code, added.json()) == (
        201,
        {"id": 1, "revision": 1, "rule_row_id": 1, "proposal_id": 2},
    )
    # Claude's proposal starts in the background, after the answer.
    assert proposals.started == [2]

    off = {**DRAFT, "mode": "off"}
    edit_preview = client.post("/api/disruptions/preview", json={**off, "editing_id": 1}).json()
    edited = client.put("/api/disruptions/1", json=off).json()
    # A new reason starts no proposal.
    renamed = client.put("/api/disruptions/1", json={**off, "reason": "Work"}).json()
    deleted = client.delete("/api/disruptions/1")

    # The reduced runs are skipped; the lifts already were.
    assert len(edit_preview["changes"]) == 5
    assert (edited["revision"], edited["proposal_id"], proposals.started) == (2, 4, [2, 4])
    assert (renamed["revision"], renamed["proposal_id"]) == (2, None)
    assert (deleted.status_code, deleted.json()) == (200, {"restored": 7, "kept": 0})
    assert disrupt.plans.plans == [active(design_plan())]
    assert client.delete("/api/disruptions/1").status_code == 404


@pytest.mark.parametrize(
    ("body", "detail"),
    [
        ({**DRAFT, "ends_on": "2026-12-06"}, END_BEFORE_START),
        ({**DRAFT, "mode": "sick"}, None),
        ({**DRAFT, "reason": "x" * 241}, None),
    ],
)
def test_a_draft_that_cannot_save_is_unprocessable_and_stores_nothing(
    client: TestClient, disrupt: Disrupt, body: dict[str, str], detail: str | None
) -> None:
    for path in ("/api/disruptions", "/api/disruptions/preview"):
        response = client.post(path, json=body)
        assert response.status_code == 422
        if detail is not None:
            # AC3: the sentence that the dialog shows.
            assert response.json() == {"detail": detail}

    assert (disrupt.store.rows, disrupt.plans.plans) == ({}, [active(design_plan())])


def test_a_refused_change_is_a_conflict_with_its_sentence(
    client: TestClient, disrupt: Disrupt, proposals: Proposals
) -> None:
    disrupt.plans.plans.append(replace(active(design_plan()), id=2, state=PlanState.PENDING))

    response = client.post("/api/disruptions", json=DRAFT)

    assert (response.status_code, response.json()) == (409, {"detail": PENDING})
    disrupt.plans.plans.pop()
    disrupt.store.rows[2] = Disruption(date(2026, 12, 13), date(2026, 12, 14), id=2, reason="Ski")
    overlap = client.post("/api/disruptions", json=DRAFT)
    assert (overlap.status_code, overlap.json()) == (
        409,
        {"detail": "This range overlaps the disruption of Dec 13 to Dec 14."},
    )
    del disrupt.store.rows[2]
    assert client.put("/api/disruptions/9", json=DRAFT).status_code == 404
    assert (disrupt.store.rows, proposals.started) == ({}, [])


def test_the_runner_sees_the_carry_options_previews_one_and_carries_it() -> None:
    carry = Carry()
    app = build_app()
    app.dependency_overrides[disruption_manager] = lambda: carry.manager
    app.dependency_overrides[carry_manager] = lambda: carry.carry
    easy = carry.run(TUESDAY).id
    body = {"lost_on": SUNDAY.isoformat(), "session_id": easy}

    with TestClient(app) as client:
        options = client.get("/api/disruptions/1/carry").json()
        preview = client.post("/api/disruptions/1/carry/preview", json=body).json()
        carried = client.post("/api/disruptions/1/carry", json=body)
        again = client.post("/api/disruptions/1/carry", json=body)
        [listed] = client.get("/api/disruptions").json()["disruptions"]
        missing = client.get("/api/disruptions/9/carry").status_code
        wrong = client.post("/api/disruptions/1/carry", json={"lost_on": "Sunday"}).status_code

    assert options["reason"] is None
    threshold, long = options["runs"]
    assert (threshold["run"]["on"], threshold["targets"]) == ("2026-12-09", [])
    assert threshold["reason"]
    assert (long["run"]["run_type"], [t["id"] for t in long["targets"]]) == ("long", [easy])
    assert (long["targets"][0]["on"], long["reason"]) == ("2026-12-15", None)
    before, after = preview["change"]["before"], preview["change"]["after"]
    assert (before["run_type"], after["run_type"], after["on"]) == ("easy", "long", "2026-12-15")
    assert (len(preview["warnings"]), preview["week_starts_on"]) == (3, "2026-12-14")
    assert preview["after_m"] > preview["before_m"]
    adjustment_id = carried.json()["adjustment_id"]
    assert (carried.status_code, adjustment_id in carry.log.rows) == (201, True)
    assert (again.status_code, again.json()) == (409, {"detail": CARRIED})
    assert listed["can_carry"] is False
    assert (listed["carried"]["on"], listed["carried"]["run_type"]) == ("2026-12-15", "long")
    assert listed["carried"]["carried_from"] == "2026-12-13"
    assert listed["carried"]["adjustment_id"] == adjustment_id
    assert (missing, wrong) == (404, 422)


class _Changed:
    """A manager that lets the store's `PlanChangedError` through."""

    def delete(self, disruption_id: int) -> None:
        del disruption_id
        raise PlanChangedError


def test_a_plan_that_changed_under_the_manager_is_a_conflict_not_an_error() -> None:
    app = build_app()
    app.dependency_overrides[disruption_manager] = _Changed
    with TestClient(app) as client:
        response = client.delete("/api/disruptions/1")

    assert (response.status_code, response.json()) == (409, {"detail": CHANGED})


@pytest.fixture
def sick() -> Sick:
    return Sick(active(design_plan()))


@pytest.fixture
def sick_client(sick: Sick) -> Iterator[TestClient]:
    app = build_app()
    app.dependency_overrides[sick_manager] = lambda: sick.manager
    app.dependency_overrides[disruption_manager] = lambda: sick.disruptions
    with TestClient(app) as client:
        yield client


def test_the_runner_logs_sick_sees_it_listed_previews_the_ramp_and_is_well_again(
    sick_client: TestClient, sick: Sick
) -> None:
    client = sick_client
    limits = {"backdate_days": 7, "ramp_days": 7, "ramp_share": 0.7}
    assert client.get("/api/sick").json() == {"open": None, "last": None, "limits": limits}
    preview = client.post("/api/sick/preview", json={"starts_on": "2026-12-07"}).json()
    assert sick.store.rows == {}

    started = client.post("/api/sick", json={"starts_on": "2026-12-07"})

    # Monday's lift, Tuesday's run and today's threshold run are skipped, as the preview showed.
    assert [c["after"]["state"] for c in preview["changes"]] == ["skipped"] * 3
    none: list[int] = []
    entry = {"id": 1, "starts_on": "2026-12-07", "ends_on": None, "days": 3, "eased": none}
    assert (started.status_code, started.json()) == (201, entry)
    assert client.get("/api/sick").json() == {"open": entry, "last": None, "limits": limits}
    # The open entry is in the disruptions list too, with no end.
    listed = client.get("/api/disruptions").json()["disruptions"]
    assert [(d["mode"], d["ends_on"], d["state"], d["days"]) for d in listed] == [
        ("sick", None, "current", 3)
    ]

    ramp = client.get("/api/sick/ramp").json()
    well = client.post("/api/sick/well").json()

    assert (len(ramp["changes"]), ramp["level_m"]) == (5, pytest.approx(24 * MILE_M))
    assert ramp["ramp_m"] < 0.7 * ramp["level_m"]
    assert ramp["changes"][0]["after"]["run_type"] == "easy"
    # The ended entry names the runs that its ramp eased: the Plan page marks only those.
    eased = sorted(c["after"]["id"] for c in ramp["changes"] if c["after"]["state"] == "planned")
    assert eased
    ended = {**entry, "ends_on": "2026-12-09", "eased": eased}
    assert well == {"sick": ended, "changed": 5, "refused": None}
    assert ramp["refused"] is None
    assert client.get("/api/sick").json() == {"open": None, "last": ended, "limits": limits}
    assert client.get("/api/sick/ramp").status_code == 404
    assert client.post("/api/sick/well").json() == {"detail": NOT_SICK}


@pytest.mark.parametrize(
    ("starts_on", "status", "detail"),
    [
        ("2026-12-10", 422, FUTURE_START),
        ("2026-12-01", 422, OLD_START),
        ("2026-12-08", 422, "You are sick since Dec 7. Mark well again first."),
        ("2026-12-04", 409, "This range overlaps the disruption of Dec 4 to Dec 5."),
        ("Monday", 422, None),
    ],
    ids=["future", "too old", "second open entry", "overlap", "no date"],
)
def test_a_sick_entry_that_cannot_start_is_refused_with_its_sentence(
    sick_client: TestClient, sick: Sick, starts_on: str, status: int, detail: str | None
) -> None:
    sick.store.rows[1] = Disruption(date(2026, 12, 7), None, DisruptionMode.SICK, 1)
    if status == 409:
        sick.store.rows[1] = Disruption(date(2026, 12, 4), date(2026, 12, 5), SICK_MODE, 1)
    rows, plans = dict(sick.store.rows), list(sick.plans.plans)

    for path in ("/api/sick/preview", "/api/sick"):
        response = sick_client.post(path, json={"starts_on": starts_on})
        assert response.status_code == status
        if detail is not None:
            assert response.json() == {"detail": detail}

    assert (sick.store.rows, sick.plans.plans, sick.log.list()) == (rows, plans, ())


class _Refused:
    """A sick manager whose change the guardrails refuse."""

    def well(self) -> None:
        raise DisruptionRefusedError(SICK_CHANGED)


class _NoRamp:
    """A sick manager whose ramp would break a guardrail: well again eases no run."""

    no_ramp = Ramp((), 24 * MILE_M, 0.0, refused="The ramp would break session length.")

    def ramp(self) -> Ramp:
        return self.no_ramp

    def well(self) -> WellAgain:
        return WellAgain(
            Disruption(date(2026, 12, 7), date(2026, 12, 9), SICK_MODE, 1), self.no_ramp
        )

    def days(self, entry: Disruption) -> int:
        return (entry.ends_on - entry.starts_on).days + 1 if entry.ends_on else 0

    def eased(self, entry: Disruption) -> frozenset[int]:
        del entry
        return frozenset()


def test_a_refused_ramp_gives_its_sentence_before_and_after_well_again() -> None:
    app = build_app()
    app.dependency_overrides[sick_manager] = _NoRamp
    with TestClient(app) as client:
        ramp = client.get("/api/sick/ramp").json()
        well = client.post("/api/sick/well").json()

    sentence = "The ramp would break session length."
    assert (ramp["changes"], ramp["refused"]) == ([], sentence)
    assert (well["changed"], well["refused"]) == (0, sentence)


def test_a_refused_well_again_is_a_conflict_with_its_sentence() -> None:
    app = build_app()
    app.dependency_overrides[sick_manager] = _Refused
    with TestClient(app) as client:
        response = client.post("/api/sick/well")

    assert (response.status_code, response.json()) == (409, {"detail": SICK_CHANGED})
