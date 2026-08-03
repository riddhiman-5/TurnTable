"""
LaserData — the live signal.

Publishes marketplace events onto a real Laser stream and consumes them back.
The backend holds the latest observed state per restaurant; nothing is read
from a file.

If LASER_CONNECTION_STRING is unset or the stream is unreachable, this raises
StreamUnavailable. It does not fall back to fake events.
"""
from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime, timezone

import laser_sdk as ls

from backend import config
from backend.models import MarketplaceEvent

log = logging.getLogger("marketplace-rescue.laser")


class StreamUnavailable(RuntimeError):
    """Laser is not configured or not reachable."""


# latest state observed off the stream, keyed by restaurant_id
_latest: dict[str, MarketplaceEvent] = {}
_consumer_task: asyncio.Task | None = None
_connected = False


def latest(restaurant_id: str) -> MarketplaceEvent | None:
    return _latest.get(restaurant_id)


def is_connected() -> bool:
    return _connected


def _require_conn() -> str:
    if not config.LASER_CONNECTION_STRING:
        raise StreamUnavailable(
            "LASER_CONNECTION_STRING is not set. Laser Stack prints it when you "
            "run ./scripts/up — copy it into .env. Not guessing one."
        )
    return config.LASER_CONNECTION_STRING


def _topic(laser):
    return laser.stream(config.LASER_STREAM).topic(config.LASER_TOPIC, cls=MarketplaceEvent)


async def publish(event: MarketplaceEvent) -> None:
    """Publish one event. Used by the simulator."""
    conn = _require_conn()
    try:
        async with await ls.Laser.connect(conn) as laser:
            topic = _topic(laser)
            await topic.ensure(partitions=1)
            await topic.publish(event).send()
    except StreamUnavailable:
        raise
    except Exception as e:
        raise StreamUnavailable(f"publish failed: {type(e).__name__}: {e}") from e


async def publish_many(events: list[MarketplaceEvent], delay: float = 0.6) -> None:
    """Publish a sequence on one connection — used for the live order trickle."""
    conn = _require_conn()
    try:
        async with await ls.Laser.connect(conn) as laser:
            topic = _topic(laser)
            await topic.ensure(partitions=1)
            for ev in events:
                await topic.publish(ev).send()
                await asyncio.sleep(delay)
    except Exception as e:
        raise StreamUnavailable(f"publish_many failed: {type(e).__name__}: {e}") from e


async def consume_forever(reader_name: str | None = None) -> None:
    """Background task: keep reading the stream, keep _latest current.

    The reader name is unique per process start. A reused name resumes from its
    stored offset, so a restarted backend would skip every event published
    before it came up — which looks exactly like "no live signal".
    """
    global _connected
    conn = _require_conn()
    if reader_name is None:
        reader_name = f"mr-backend-{uuid.uuid4().hex[:8]}"

    log.info("Laser consumer starting as reader %s", reader_name)
    async with await ls.Laser.connect(conn) as laser:
        topic = _topic(laser)
        await topic.ensure(partitions=1)
        records = topic.records(reader_name)
        _connected = True
        log.info("Laser consumer subscribed to %s/%s", config.LASER_STREAM, config.LASER_TOPIC)
        try:
            while True:
                rec = await records.next()
                if rec is None:
                    await asyncio.sleep(0.2)
                    continue
                ev = rec.value
                _latest[ev.restaurant_id] = ev
                log.info("live event: %s orders=%s mins=%s",
                         ev.restaurant_id, ev.order_count, ev.minutes_remaining)
        finally:
            _connected = False


async def _supervised() -> None:
    """Run the consumer and make any failure loud instead of silent."""
    try:
        await consume_forever()
    except asyncio.CancelledError:
        raise
    except Exception:
        log.exception("LaserData consumer DIED — no live signal will appear")


def start_consumer() -> asyncio.Task:
    global _consumer_task
    if _consumer_task is None or _consumer_task.done():
        _consumer_task = asyncio.create_task(_supervised())
    return _consumer_task


async def stop_consumer() -> None:
    global _consumer_task
    if _consumer_task and not _consumer_task.done():
        _consumer_task.cancel()
        try:
            await _consumer_task
        except asyncio.CancelledError:
            pass
    _consumer_task = None


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()
