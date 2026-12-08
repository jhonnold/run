import asyncio
import logging
from collections.abc import Awaitable, Callable

from run_app.errors import DatabaseUnavailableError

CHECK_SECONDS = 60
"""How often the poller asks whether a sync is due."""

logger = logging.getLogger(__name__)


def poll_each(*polls: Callable[[], None]) -> Callable[[], None]:
    """One poll that calls each of `polls` in turn. An error in one is logged, so that the others
    still run."""

    def poll() -> None:
        for each in polls:
            try:
                each()
            except Exception:
                logger.exception("A Garmin poll failed")

    return poll


async def poll_garmin(
    poll: Callable[[], None],
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    polled: asyncio.Event | None = None,
    then: Callable[[], None] | None = None,
) -> None:
    """Call `poll`, then `then`, in a worker thread every minute until the task is cancelled.

    `polled` is set once each `poll` has ended, with or without an error, before `then` starts."""
    while True:
        try:
            await asyncio.to_thread(poll)
        except DatabaseUnavailableError:
            logger.exception("The Garmin poll could not read the database")
        finally:
            if polled is not None:
                polled.set()
        if then is not None:
            await asyncio.to_thread(then)
        await sleep(CHECK_SECONDS)


LINK_SECONDS = 60
"""How often the link job links the activities again, so that a day that ends becomes missed."""


async def link_sessions(
    link: Callable[[], None],
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> None:
    """Call `link` in a worker thread every minute until the task is cancelled.

    It sleeps first: the app links once at startup. It runs apart from the Garmin poll.
    """
    while True:
        await sleep(LINK_SECONDS)
        await asyncio.to_thread(link_once, link)


def link_tick(skip: Callable[[], None], link: Callable[[], None]) -> Callable[[], None]:
    """A tick of the link job: the sick days first, so that a sick day is skipped before the link
    could make it missed, then the link. An error of the skip is logged, and the link runs."""

    def tick() -> None:
        try:
            skip()
        except Exception:  # Every error is logged, and the next tick tries again.
            logger.exception("Skipping the sick days failed")
        link()

    return tick


class TickLinker:
    """The link of a job that links after its own work, the Hevy read: one tick of the link job,
    so that it skips the sick days first too."""

    def __init__(self, skip: Callable[[], None], link: Callable[[], None]) -> None:
        self._tick = link_tick(skip, link)

    def link(self) -> None:
        self._tick()


def link_once(link: Callable[[], None]) -> None:
    """Call `link` and log any error, so that a bug in linking never ends the job or the app."""
    try:
        link()
    except Exception:  # Every error is logged, and the next run tries again.
        logger.exception("Linking the activities failed")


async def poll_hevy(
    send: Callable[[], None],
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    seconds: float = CHECK_SECONDS,
    name: str = "send",
) -> None:
    """Call `send` in a worker thread every `seconds` until the task is cancelled. The workout
    read runs the same way, with `name` "read" in its log.

    Any error of a send is logged, so this task never ends on one and the Garmin poll, which is
    another task, never depends on Hevy.
    """
    while True:
        try:
            await asyncio.to_thread(send)
        except Exception:
            logger.exception("The Hevy %s failed", name)
        await sleep(seconds)


async def run_once(job: Callable[[], object], name: str) -> None:
    """Call `job` once in a worker thread. Any error is logged, so no other task depends on it."""
    try:
        await asyncio.to_thread(job)
    except Exception:
        logger.exception("The %s failed", name)


ADJUST_SECONDS = 60
"""How often the adjustment job asks whether a trigger check is due."""


async def adjust_plan(
    check: Callable[[], None],
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> None:
    """Call `check` in a worker thread every minute until the task is cancelled.

    It checks first, so that downtime is caught up. It runs apart from the sync and the link
    job, because Claude can take minutes.
    """
    while True:
        await asyncio.to_thread(adjust_once, check)
        await sleep(ADJUST_SECONDS)


def adjust_each(check: Callable[[], None], suggest: Callable[[], None]) -> Callable[[], None]:
    """One tick of the adjustment job: the trigger check, then the suggestion check. An error in
    one is logged, under its own name, so that the other still runs."""

    def tick() -> None:
        adjust_once(check)
        try:
            suggest()
        except Exception:  # Every error is logged, and the next tick tries again.
            logger.exception("Checking the suggestions failed")

    return tick


def adjust_once(check: Callable[[], None]) -> None:
    """Call `check` and log any error, so that a bug never ends the job or the app."""
    try:
        check()
    except Exception:  # Every error is logged, and the next run tries again.
        logger.exception("Checking the triggers failed")


ADVANCE_SECONDS = 60
"""How often the recovery job checks whether a goal event or a recovery block has passed."""


async def advance_plans(
    advance: Callable[[], None],
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ready: asyncio.Event | None = None,
) -> None:
    """Call `advance` in a worker thread every minute until the task is cancelled.

    The first call waits for `ready`, the end of the first Garmin poll, so that a race that the
    app missed while it was off is synced before the result is looked for. One call ends before
    the next one starts.
    """
    if ready is not None:
        await ready.wait()
    while True:
        await asyncio.to_thread(advance_once, advance)
        await sleep(ADVANCE_SECONDS)


def advance_once(advance: Callable[[], None]) -> None:
    """Call `advance` and log any error, so that a bug never ends the job or touches the others."""
    try:
        advance()
    except Exception:  # Every error is logged, and the next run tries again.
        logger.exception("Advancing the plans failed")


REVIEW_SECONDS = 60
"""How often the weekly review job asks whether the review of the latest week is due."""


async def review_weekly(
    review: Callable[[], None],
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ready: asyncio.Event | None = None,
) -> None:
    """Call `review` in a worker thread every minute until the task is cancelled.

    It reviews first, so that a Sunday evening that the app missed is caught up at startup. The
    first call waits for `ready`, the end of the first Garmin poll, so that the score counts the
    runs that the app missed while it was off. It runs apart from the other jobs, because Claude
    can take minutes.
    """
    if ready is not None:
        await ready.wait()
    while True:
        await asyncio.to_thread(review_once, review)
        await sleep(REVIEW_SECONDS)


def review_once(review: Callable[[], None]) -> None:
    """Call `review` and log any error, so that a bug never ends the job or the app."""
    try:
        review()
    except Exception:  # Every error is logged, and the next run tries again.
        logger.exception("The weekly review failed")
