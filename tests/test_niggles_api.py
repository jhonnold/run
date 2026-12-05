from collections.abc import Iterator
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from run_app.api.niggles import NOT_FOUND, niggle_manager
from run_app.app import build_app
from run_app.guardrails import HARD_RUNS
from run_app.managers.disruptions import PENDING
from run_app.models import PlanState, RunSession
from run_app.niggles import OPEN, RESOLVED
from tests.plans import day
from tests.test_niggles import Niggles

DRAFT = {"body_part": "achilles", "side": "left", "severity": 3, "starts_on": "2026-12-14"}
"""A left Achilles niggle at 3 from today, Monday of week 2 of the `Niggles` plan."""


@pytest.fixture
def niggles() -> Niggles:
    return Niggles()


@pytest.fixture
def client(niggles: Niggles) -> Iterator[TestClient]:
    app = build_app()
    app.dependency_overrides[niggle_manager] = lambda: niggles.manager
    with TestClient(app) as client:
        yield client


def _hard(niggles: Niggles) -> list[RunSession]:
    sessions = niggles.plans.plans[0].sessions
    return [s for s in sessions if s.run_type in HARD_RUNS and s.on >= niggles.today]


def test_a_niggle_is_previewed_saved_raised_lowered_and_resolved(
    client: TestClient, niggles: Niggles
) -> None:
    preview = client.post("/api/niggles/preview", json=DRAFT).json()
    assert preview["limits"][:2] == ["No hills and no strides", "Long run at most 75 min"]
    assert preview["changes"]
    assert niggles.store.rows == {}

    saved = client.post("/api/niggles", json=DRAFT)

    assert saved.status_code == 201
    body = saved.json()
    assert body["niggle"] == {
        "id": 1,
        "name": "Left Achilles",
        "body_part": "achilles",
        "side": "left",
        "severity": 3,
        "starts_on": "2026-12-14",
        "resolved_on": None,
        "days": 1,
        "limits": preview["limits"],
    }
    assert body["rule_row_id"] == niggles.log.list()[0].id
    assert _hard(niggles)
    # The preview of a new severity names the niggle that it edits, and writes nothing.
    edit = DRAFT | {"severity": 7, "editing_id": 1}
    previewed = client.post("/api/niggles/preview", json=edit).json()
    assert (previewed["limits"][1], bool(previewed["changes"])) == ("No hard session", True)
    assert _hard(niggles)
    # Up: the limits apply again, and no hard session stays. Down: no session comes back.
    raised = client.put("/api/niggles/1", json={"severity": 7}).json()
    assert raised["niggle"]["limits"][1] == "No hard session"
    assert not _hard(niggles)
    after_raise = list(niggles.plans.plans)
    lowered = client.put("/api/niggles/1", json={"severity": 2}).json()
    assert (lowered["niggle"]["severity"], lowered["rule_row_id"]) == (2, None)
    assert niggles.plans.plans == after_raise
    niggles.today = day(2, 3)
    resolved = client.post("/api/niggles/1/resolve").json()
    assert (resolved["resolved_on"], resolved["days"]) == ("2026-12-17", 4)
    assert niggles.plans.plans == after_raise
    listed = client.get("/api/niggles").json()
    assert [n["id"] for n in listed["niggles"]] == [1]
    limits = listed["limits"]
    assert (limits["hard_severity"], limits["long_run_max_min"]) == (6, 75)
    assert (limits["severe_run_max_min"], limits["backdate_days"]) == (45, 28)
    assert limits["words"] == ["hill", "stride"]
    assert {"body_part": "calf", "names": limits["exercises"][3]["names"]} == limits["exercises"][3]


def test_each_refusal_has_its_status_and_sentence(client: TestClient, niggles: Niggles) -> None:
    client.post("/api/niggles", json=DRAFT)
    again = client.post("/api/niggles", json=DRAFT)
    assert again.status_code == 422
    assert again.json()["detail"] == OPEN.format(name="left Achilles", on="Dec 14")
    assert client.put("/api/niggles/9", json={"severity": 4}).json() == {"detail": NOT_FOUND}
    assert client.put("/api/niggles/9", json={"severity": 4}).status_code == 404
    # The body takes the closed sets and a severity from 1 to 10 only.
    for bad in ({"severity": 11}, {"side": "up"}, {"body_part": "elbow"}):
        assert client.post("/api/niggles/preview", json=DRAFT | bad).status_code == 422
    client.post("/api/niggles/1/resolve")
    resolved = client.put("/api/niggles/1", json={"severity": 4})
    assert (resolved.status_code, resolved.json()["detail"]) == (422, RESOLVED)
    niggles.plans.plans.append(replace(niggles.plans.plans[0], id=2, state=PlanState.PENDING))
    refused = client.post("/api/niggles", json=DRAFT | {"body_part": "knee"})
    assert (refused.status_code, refused.json()["detail"]) == (409, PENDING)
