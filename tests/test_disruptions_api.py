from collections.abc import Iterator
from datetime import date

import pytest
from fastapi.testclient import TestClient

from run_app.api.disruptions import disruption_manager
from run_app.app import build_app
from run_app.models import Disruption, DisruptionMode
from tests.plans import active, design_plan
from tests.test_disruptions import WEEK_1, Disrupt


@pytest.fixture
def disrupt() -> Disrupt:
    return Disrupt(active(design_plan()))


@pytest.fixture
def client(disrupt: Disrupt) -> Iterator[TestClient]:
    app = build_app()
    app.dependency_overrides[disruption_manager] = lambda: disrupt.manager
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
        },
    ]
    assert listed["limits"] == {
        "max_days": 28,
        "max_ahead_days": 365,
        "reason_max": 60,
        "reduced_run_max_min": 30,
        "proposal_min_days": 4,
        "nearby_weeks": 1,
    }
