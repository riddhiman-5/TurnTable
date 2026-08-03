#!/usr/bin/env python3
"""
Live event producer.

Publishes a marketplace event sequence into LaserData. This is the "motion" half
of the demo — the events genuinely travel through Laser, they are not read from
a file.

Run:  python3 backend/data/simulator.py
      python3 backend/data/simulator.py --orders 29 --minutes 38

THE DEMO SCENARIO IS DELIBERATELY NOT IN THE SEED DATA.
Burger House at 29 orders with 38 minutes left does not match any row in
historical_campaigns_v2.csv. The system has to generalise from similar Friday
evenings rather than replay a stored answer. If you change these numbers, check
them against the CSV first.
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from backend.models import MarketplaceEvent                     # noqa: E402
from backend.services import laserdata_service as laser         # noqa: E402

RESTAURANT_ID = "R001"
CAPACITY = 100
EXPECTED = 78
DAY = "Friday"
WINDOW = "18:00-19:00"
CONTEXT = "normal"


def build(order_count: int, minutes_remaining: int,
          event_type: str = "ORDER_CREATED") -> MarketplaceEvent:
    return MarketplaceEvent(
        restaurant_id=RESTAURANT_ID,
        event_type=event_type,
        order_count=order_count,
        capacity=CAPACITY,
        expected_orders=EXPECTED,
        minutes_remaining=minutes_remaining,
        day_of_week=DAY,
        time_window=WINDOW,
        context_tag=CONTEXT,
        timestamp=datetime.now(timezone.utc).isoformat(),
    )


async def run(start_orders: int, start_minutes: int, ticks: int, delay: float) -> int:
    print("Marketplace Rescue — live event producer")
    print(f"  stream : {laser.config.LASER_STREAM}/{laser.config.LASER_TOPIC}")
    print(f"  scenario: {RESTAURANT_ID} {DAY} {WINDOW} ({CONTEXT}) "
          f"capacity {CAPACITY}, expected {EXPECTED}\n")

    events = [build(start_orders, start_minutes, "CAPACITY_UPDATE")]
    orders, minutes = start_orders, start_minutes
    for i in range(ticks):
        orders += 1
        minutes = max(minutes - 1, 1)
        events.append(build(orders, minutes))

    try:
        for ev in events:
            await laser.publish(ev)
            print(f"  -> {ev.event_type:<16} orders={ev.order_count:<3} "
                  f"unused={CAPACITY - ev.order_count:<3} "
                  f"{ev.minutes_remaining} min left")
            await asyncio.sleep(delay)
    except laser.StreamUnavailable as e:
        print(f"\nFAIL: {e}")
        return 1

    final = events[-1]
    print(f"\n  Published {len(events)} events.")
    print(f"  Final state: {final.order_count}/{CAPACITY} orders, "
          f"{CAPACITY - final.order_count} unused, {final.minutes_remaining} min left")
    print("  The backend consumer should now be showing a LIVE OPPORTUNITY.")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--orders", type=int, default=29,
                    help="starting order count (default 29 — not present in seed data)")
    ap.add_argument("--minutes", type=int, default=38, help="minutes remaining")
    ap.add_argument("--ticks", type=int, default=4, help="how many ORDER_CREATED events")
    ap.add_argument("--delay", type=float, default=0.8, help="seconds between events")
    a = ap.parse_args()
    return asyncio.run(run(a.orders, a.minutes, a.ticks, a.delay))


if __name__ == "__main__":
    sys.exit(main())
