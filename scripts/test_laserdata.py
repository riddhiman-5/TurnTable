#!/usr/bin/env python3
"""
VERIFICATION 2/4 — LaserData

Proves a real round trip through the live event stream:
connect -> ensure topic -> publish one event -> read the same event back.

Run:  python3 scripts/test_laserdata.py

Requires LASER_CONNECTION_STRING in the environment or .env.
This script will NOT guess a connection string. If it's missing it stops and
tells you where to find it.

API surface confirmed by introspecting the installed laser_sdk 0.0.1:
  Laser.connect(connection_string)      -> async context manager
  laser.stream(name).topic(name, cls=)  -> Topic
  Topic.ensure(partitions)
  Topic.publish(obj).send()
  Topic.records(reader_name).next()
"""
import asyncio
import os
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

try:
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
except ImportError:
    pass

try:
    import laser_sdk as ls
except ImportError:
    print("FAIL: laser_sdk not installed.  pip install laser-sdk")
    sys.exit(1)

CONN = os.environ.get("LASER_CONNECTION_STRING", "").strip()
STREAM = os.environ.get("LASER_STREAM", "marketplace")

# Deliberately NOT the demo topic.
#
# A Laser topic is typed by the dataclass you bind with cls=. This probe uses a
# 4-field record; the app publishes a 10-field one. Sharing a topic means each
# side hits TypedDecodeError trying to read the other's records — which is
# exactly how the backend consumer died silently the first time round.
# One schema per topic. Always.
TOPIC = os.environ.get("LASER_PROBE_TOPIC", "connection-probe")


@dataclass
class MarketplaceEvent:
    restaurant_id: str
    event_type: str
    order_count: int
    timestamp: str


async def run() -> int:
    if not CONN:
        print("FAIL: LASER_CONNECTION_STRING is not set.")
        print()
        print("  Local Laser Stack prints the connection string when you run ./scripts/up")
        print("  Copy it into .env as:")
        print("      LASER_CONNECTION_STRING=<the string from your terminal>")
        print()
        print("  Not inventing one. See docs.laserdata.com/laser-sdk/connect")
        return 1

    safe = CONN.split("@")[-1] if "@" in CONN else CONN
    print(f"[1/4] Connecting to Laser at ...{safe}")
    try:
        laser_cm = await ls.Laser.connect(CONN)
    except Exception as e:
        print(f"  FAIL: {type(e).__name__}: {e}")
        print("\n  Is Laser Stack up?  cd laser-stack && ./scripts/up")
        return 1

    async with laser_cm as laser:
        print("  OK — connected")

        print(f"[2/4] Ensuring stream {STREAM!r} / topic {TOPIC!r} ...")
        try:
            topic = laser.stream(STREAM).topic(TOPIC, cls=MarketplaceEvent)
            await topic.ensure(partitions=1)
        except Exception as e:
            print(f"  FAIL: {type(e).__name__}: {e}")
            return 1
        print("  OK — topic ready")

        marker = datetime.now(timezone.utc).isoformat()
        event = MarketplaceEvent(
            restaurant_id="PROBE",
            event_type="CONNECTION_PROBE",
            order_count=42,
            timestamp=marker,
        )

        print("[3/4] Publishing one event ...")
        try:
            await topic.publish(event).send()
        except Exception as e:
            print(f"  FAIL: publish rejected: {type(e).__name__}: {e}")
            return 1
        print(f"  OK — published {event}")

        print("[4/4] Reading it back ...")
        try:
            records = topic.records("mr-verify-reader")
            received = None
            for _ in range(50):  # bounded wait, ~5s
                rec = await asyncio.wait_for(records.next(), timeout=5)
                if rec is None:
                    await asyncio.sleep(0.1)
                    continue
                if getattr(rec.value, "timestamp", None) == marker:
                    received = rec.value
                    break
        except asyncio.TimeoutError:
            print("  FAIL: published but nothing came back within 5s.")
            return 1
        except Exception as e:
            print(f"  FAIL: consume failed: {type(e).__name__}: {e}")
            return 1

        if received is None:
            print("  FAIL: read records, but not the one just published.")
            return 1

        print(f"  OK — read back: {received}")

    print("\n  LASERDATA VERIFIED — publish and consume both work on a live stream.")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(run()))
