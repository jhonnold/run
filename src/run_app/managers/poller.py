import asyncio
import logging
from collections.abc import Awaitable, Callable

from run_app.errors import DatabaseUnavailableError

CHECK_SECONDS = 60
"""How often the poller asks whether a sync is due."""

logger = logging.getLogger(__name__)


async def poll_garmin(
    poll: Callable[[], None],
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> None:
    """Call `poll` in a worker thread every minute until the task is cancelled."""
    while True:
        try:
            await asyncio.to_thread(poll)
        except DatabaseUnavailableError:
            logger.exception("The Garmin poll could not read the database")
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
) -> None:
    """Call `send` in a worker thread every `seconds` until the task is cancelled.

    Any error of a send is logged, so this task never ends on one and the Garmin poll, which is
    another task, never depends on Hevy.
    """
    while True:
        try:
            await asyncio.to_thread(send)
        except Exception:
            logger.exception("The Hevy send failed")
        await sleep(seconds)
