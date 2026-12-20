"""Standalone worker loop for escalation checks, outbox delivery, and orphan GC."""
from __future__ import annotations

import asyncio
import logging

from app.core.database import session_scope
from app.workers.tasks import (
    cleanup_orphan_attachments,
    process_outbox_batch,
    run_escalation_tick,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("teamchat.worker")


async def run_forever(interval_seconds: int = 30) -> None:
    logger.info("TeamChat worker started (interval=%ss)", interval_seconds)
    while True:
        try:
            async with session_scope() as db:
                esc = await run_escalation_tick(db)
                obx = await process_outbox_batch(db)
                gc = await cleanup_orphan_attachments(db)
                if esc["escalated"] or esc["reminded"] or obx["sent"] or gc["count"]:
                    logger.info("tick escalated=%d reminded=%d sent=%d gc=%d",
                                len(esc["escalated"]), len(esc["reminded"]), len(obx["sent"]), gc["count"])
        except Exception:
            logger.exception("worker tick failed")
        await asyncio.sleep(interval_seconds)


if __name__ == "__main__":
    asyncio.run(run_forever())
