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
