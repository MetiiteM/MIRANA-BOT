import asyncio
import logging

from app.core.config import Settings
from app.core.logging import configure_logging

logger = logging.getLogger(__name__)


async def run() -> None:
    logger.info("Worker started. Job processing is not enabled in Phase 0.")
    try:
        await asyncio.Event().wait()
    finally:
        logger.info("Worker stopped.")


def main() -> None:
    configure_logging(Settings())
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        return


if __name__ == "__main__":
    main()
