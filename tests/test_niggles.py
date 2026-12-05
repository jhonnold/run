from datetime import date

import pytest

from run_app.errors import InvalidNiggleError
from run_app.models import BodyPart, Niggle, Side
from run_app.niggles import (
    FUTURE_START,
    OLD_START,
    RESOLVED,
    SEVERITY,
    check_niggle,
    limit_lines,
    name,
)

TODAY = date(2026, 12, 9)
ACHILLES = Niggle(TODAY, BodyPart.ACHILLES, Side.LEFT, 3)


@pytest.mark.parametrize(
    ("draft", "editing", "sentence"),
    [
        (Niggle(TODAY, BodyPart.KNEE, Side.LEFT, 0), None, SEVERITY),
        (Niggle(TODAY, BodyPart.KNEE, Side.LEFT, 11), None, SEVERITY),
        (Niggle(date(2026, 12, 10), BodyPart.KNEE, Side.LEFT, 3), None, FUTURE_START),
        (Niggle(date(2026, 11, 10), BodyPart.KNEE, Side.LEFT, 3), None, OLD_START),
        # The same body part and side as an open niggle: update it instead.
        (
            Niggle(TODAY, BodyPart.ACHILLES, Side.LEFT, 5),
            None,
            "Your left Achilles niggle is open since Dec 2. Update its severity instead.",
        ),
        # Severity first, then whether the stored niggle can change.
        (Niggle(TODAY, BodyPart.ACHILLES, Side.LEFT, 0), None, SEVERITY),
        (
            Niggle(TODAY, BodyPart.KNEE, Side.LEFT, 4),
            Niggle(date(2026, 11, 1), BodyPart.KNEE, Side.LEFT, 3, 2, TODAY),
            RESOLVED,
        ),
    ],
)
def test_a_niggle_with_a_problem_is_refused_with_its_sentence(
    draft: Niggle, editing: Niggle | None, sentence: str
) -> None:
    others = [Niggle(date(2026, 12, 2), BodyPart.ACHILLES, Side.LEFT, 3, 1)]

    with pytest.raises(InvalidNiggleError) as raised:
        check_niggle(draft, others, TODAY, editing=editing)

    assert str(raised.value) == sentence


def test_a_niggle_may_start_up_to_28_days_back_and_one_per_body_part_and_side_is_open() -> None:
    open_left = Niggle(date(2026, 12, 2), BodyPart.ACHILLES, Side.LEFT, 3, 1)
    resolved_right = Niggle(date(2026, 12, 2), BodyPart.ACHILLES, Side.RIGHT, 3, 2, TODAY)
    others = [open_left, resolved_right]
    right = Niggle(date(2026, 11, 11), BodyPart.ACHILLES, Side.RIGHT, 7)

    assert check_niggle(right, others, TODAY) == right
    both = Niggle(TODAY, BodyPart.ACHILLES, Side.BOTH, 1)
    assert check_niggle(both, others, TODAY) == both
    # An update keeps the start date, even one older than 28 days now.
    old = Niggle(date(2026, 10, 1), BodyPart.KNEE, Side.LEFT, 3, 3)
    assert check_niggle(Niggle(TODAY, BodyPart.HIP, Side.RIGHT, 8), others, TODAY, editing=old) == (
        Niggle(date(2026, 10, 1), BodyPart.KNEE, Side.LEFT, 8, 3)
    )


def test_a_niggle_is_named_by_its_side_and_body_part() -> None:
    assert name(ACHILLES) == "Left Achilles"
    assert name(Niggle(TODAY, BodyPart.KNEE, Side.RIGHT, 3)) == "Right knee"
    assert name(Niggle(TODAY, BodyPart.BACK, Side.BOTH, 3)) == "Back (both sides)"


def test_the_limits_grow_with_the_severity_and_combine_across_niggles() -> None:
    assert limit_lines([]) == ()
    assert limit_lines([ACHILLES]) == (
        "No hills and no strides",
        "Long run at most 75 min",
        "No Bulgarian split squat, Reverse lunge, Step-up, Single-leg calf raise, Box jump",
    )
    knee = Niggle(TODAY, BodyPart.KNEE, Side.RIGHT, 7)
    # The highest severity sets the caps, and the exercises of both body parts are out.
    assert limit_lines([ACHILLES, knee]) == (
        "No hills and no strides",
        "No hard session",
        "Each run at most 45 min",
        (
            "No Goblet squat, Bulgarian split squat, Reverse lunge, Step-up, Single-leg calf "
            "raise, Box jump, Back squat, Leg press"
        ),
    )
