#!/usr/bin/env python3
"""
Offline logic tests — no sponsor services required.

Checks the two pieces of pure logic that decide whether the demo works:
  1. the opportunity detector fires on the demo scenario
  2. the outcome maths produce believable, deterministic numbers

Historical memory is reconstructed straight from historical_campaigns_v2.csv, so
this exercises the same data FalkorDB will return without needing the database.

Run:  python3 scripts/test_logic.py
"""
from __future__ import annotations

import csv
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.models import (HistoricalCampaign, MarketplaceEvent,  # noqa: E402
                            MemoryResult, StrategistDecision)
from backend.opportunity import detector, outcome as oc            # noqa: E402

FAILS: list[str] = []


def check(label: str, cond: bool, detail: str = "") -> None:
    print(f"  {'PASS' if cond else 'FAIL'}  {label}" + (f"  — {detail}" if detail else ""))
    if not cond:
        FAILS.append(label)


def memory_from_csv(restaurant_id="R001", day="Friday", tag="normal") -> MemoryResult:
    rows = list(csv.DictReader((ROOT / "historical_campaigns_v2.csv").open()))
    sel = [r for r in rows if r["restaurant_id"] == restaurant_id
           and r["day_of_week"] == day and r["context_tag"] == tag]
    sel.sort(key=lambda r: -int(r["orders_generated"]))

    campaigns = [
        HistoricalCampaign(
            campaign_id=r["campaign_id"], offer_type=r["offer_type"],
            discount_percent=int(r["discount_percent"]),
            target_segment=r["target_segment"],
            conversion_rate=float(r["segment_conversion_rate"]),
            target_count=int(r["target_count"]),
            duration_minutes=int(r["duration_minutes"]),
            orders_generated=int(r["orders_generated"]),
            incremental_revenue=int(r["incremental_revenue"]),
            discount_cost=int(r["discount_cost"]),
            margin_impact=r["margin_impact"], context_tag=r["context_tag"],
            utilization_band="severe", timestamp=r["timestamp"],
        ) for r in sel
    ]
    all_r = [r for r in rows if r["restaurant_id"] == restaurant_id]
    segs: dict[str, list[float]] = {}
    for r in all_r:
        segs.setdefault(r["target_segment"], []).append(float(r["segment_conversion_rate"]))
    perf = sorted(
        ({"segment": s, "avg_conversion_rate": round(sum(v) / len(v), 4),
          "best_orders": 0, "campaign_count": len(v)} for s, v in segs.items()),
        key=lambda d: -d["avg_conversion_rate"])

    safe = [c for c in campaigns if c.margin_impact in ("positive", "neutral")]
    return MemoryResult(
        restaurant_id=restaurant_id, restaurant_name="Burger House",
        margin_percent=int(all_r[0]["restaurant_margin_percent"]),
        match_count=len(campaigns), campaigns=campaigns,
        segment_performance=perf, best=safe[0] if safe else None,
    )


def demo_event(orders=29, minutes=38) -> MarketplaceEvent:
    return MarketplaceEvent(
        restaurant_id="R001", event_type="ORDER_CREATED", order_count=orders,
        capacity=100, expected_orders=78, minutes_remaining=minutes,
        day_of_week="Friday", time_window="18:00-19:00", context_tag="normal",
        timestamp=datetime.now(timezone.utc).isoformat(),
    )


def main() -> int:
    print("\n=== 1. Demo scenario is genuinely new ===")
    rows = list(csv.DictReader((ROOT / "historical_campaigns_v2.csv").open()))
    clash = [r for r in rows if r["restaurant_id"] == "R001" and r["current_orders"] == "29"]
    check("29 orders does not appear in seed data", not clash,
          "system must generalise, not replay")

    print("\n=== 2. Opportunity detector ===")
    opp = detector.detect(demo_event(), "Burger House")
    check("fires on the demo scenario", opp.detected, "; ".join(opp.blocked_by) or "detected")
    check("urgency is high", opp.urgency == "high", f"got {opp.urgency}")
    check("unused capacity = 71", opp.unused_capacity == 71, str(opp.unused_capacity))
    check("shortfall vs expected = 49", opp.shortfall_vs_expected == 49,
          str(opp.shortfall_vs_expected))

    quiet = detector.detect(demo_event(orders=76, minutes=38), "Burger House")
    check("does NOT fire when near capacity", not quiet.detected,
          "; ".join(quiet.blocked_by))
    late = detector.detect(demo_event(orders=29, minutes=3), "Burger House")
    check("does NOT fire when too late to act", not late.detected,
          "; ".join(late.blocked_by))

    print("\n=== 3. Memory reconstruction ===")
    mem = memory_from_csv()
    check("7 comparable campaigns", mem.match_count == 7, str(mem.match_count))
    check("best pick is margin-safe",
          mem.best is not None and mem.best.margin_impact in ("positive", "neutral"),
          f"{mem.best.campaign_id} {mem.best.discount_percent}% {mem.best.margin_impact}"
          if mem.best else "none")
    check("best is NOT the 20% margin-negative campaign",
          mem.best is not None and mem.best.discount_percent != 20,
          f"{mem.best.discount_percent}%" if mem.best else "none")
    top_seg = mem.segment_performance[0]["segment"]
    check("nearby_repeat_customers ranks first by conversion",
          top_seg == "nearby_repeat_customers", top_seg)

    print("\n=== 4. Margin impact bucketing matches the seed data's own labels ===")
    check("22% margin, 15% discount -> positive",
          oc.margin_impact_of(22, 15) == "positive", oc.margin_impact_of(22, 15))
    check("22% margin, 20% discount -> negative",
          oc.margin_impact_of(22, 20) == "negative", oc.margin_impact_of(22, 20))
    check("19% margin, 20% discount -> negative",
          oc.margin_impact_of(19, 20) == "negative", oc.margin_impact_of(19, 20))

    print("\n=== 5. Outcome maths for the expected decision ===")
    decision = StrategistDecision(
        action="launch_offer", discount_percent=15,
        target_segment="nearby_repeat_customers", target_count=180,
        duration_minutes=45, expected_orders=31,
        reason="test",
    )
    out = oc.simulate(opp, mem, decision, "MR-TEST", "executed")
    aov = oc.average_order_value(mem)
    print(f"       avg order value from history: ${aov:.2f}")
    print(f"       orders={out.orders_generated} revenue=${out.incremental_revenue} "
          f"cost=${out.discount_cost} net=${out.net_revenue} "
          f"capacity_recovered={out.capacity_recovered_percent}%")

    check("orders land in the 28-35 range", 28 <= out.orders_generated <= 35,
          str(out.orders_generated))
    check("orders never exceed unused capacity",
          out.orders_generated <= opp.unused_capacity)
    check("revenue is positive", out.incremental_revenue > 0)
    check("discount cost = 15% of revenue",
          out.discount_cost == round(out.incremental_revenue * 0.15),
          f"{out.discount_cost} vs {round(out.incremental_revenue * 0.15)}")
    check("net revenue positive", out.net_revenue > 0)
    check("margin impact positive at 15%", out.margin_impact == "positive",
          out.margin_impact)
    check("trickle is monotonic and ends at total",
          out.order_trickle == sorted(out.order_trickle)
          and out.order_trickle[-1] == out.orders_generated,
          str(out.order_trickle))

    print("\n=== 6. Determinism ===")
    again = oc.simulate(opp, mem, decision, "MR-TEST2", "executed")
    check("same inputs produce identical numbers",
          again.orders_generated == out.orders_generated
          and again.incremental_revenue == out.incremental_revenue,
          "demo is repeatable")

    print("\n=== 7. The 20% trap ===")
    bad = StrategistDecision(
        action="launch_offer", discount_percent=20,
        target_segment="nearby_repeat_customers", target_count=180,
        duration_minutes=45, expected_orders=34, reason="test",
    )
    bad_out = oc.simulate(opp, mem, bad, "MR-BAD", "executed")
    print(f"       20% -> {bad_out.orders_generated} orders, "
          f"gross ${bad_out.incremental_revenue}, "
          f"restaurant keeps ${bad_out.restaurant_profit}, {bad_out.margin_impact}")
    print(f"       15% -> {out.orders_generated} orders, "
          f"gross ${out.incremental_revenue}, "
          f"restaurant keeps ${out.restaurant_profit}, {out.margin_impact}")
    check("20% is flagged margin-negative", bad_out.margin_impact == "negative")
    check("20% does generate more gross orders (the trap is real)",
          bad_out.orders_generated > out.orders_generated,
          f"{bad_out.orders_generated} vs {out.orders_generated}")
    check("but the restaurant keeps MORE at 15% than at 20%",
          out.restaurant_profit > bad_out.restaurant_profit,
          f"${out.restaurant_profit} vs ${bad_out.restaurant_profit}")

    print("\n" + "=" * 60)
    if FAILS:
        print(f"{len(FAILS)} FAILED: {', '.join(FAILS)}")
        return 1
    print("ALL LOGIC TESTS PASSED — detector fires, maths hold, demo is deterministic.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
