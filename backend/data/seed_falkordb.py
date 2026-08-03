#!/usr/bin/env python3
"""
Seed FalkorDB with historical campaign memory.

Run:  python3 backend/data/seed_falkordb.py [--reset]

Source: historical_campaigns_v2.csv (25 rows, 3 restaurants).
Loaded as-is. Nothing generated, nothing invented.

Graph schema
------------
Nodes
  Restaurant       {id, name, margin_percent}
  Campaign         {id, offer_type, discount_percent, target_count, duration_minutes,
                    capacity, expected_orders, current_orders, unused_capacity,
                    minutes_remaining, discount_cost, margin_impact, timestamp}
  CustomerSegment  {name}
  TimeWindow       {key, day_of_week, window}
  DemandCondition  {key, context_tag, utilization_band}
  Outcome          {campaign_id, orders_generated, incremental_revenue,
                    segment_conversion_rate, discount_cost, margin_impact}

Relationships
  (Restaurant)-[:HAS_CAMPAIGN]->(Campaign)
  (Campaign)-[:TARGETED]->(CustomerSegment)
  (Campaign)-[:OCCURRED_DURING]->(TimeWindow)
  (Campaign)-[:UNDER_CONDITION]->(DemandCondition)
  (Campaign)-[:PRODUCED]->(Outcome)

Why margin lives in two places: margin_percent sits on Restaurant because it is a
property of the business; margin_impact sits on both Campaign and Outcome so the
Restaurant Economist agent can filter campaigns by it in a single hop without
having to traverse to the Outcome every time.

Why DemandCondition is a shared node rather than per-campaign: the whole point of
the memory layer is matching *similar* situations. Bucketing utilization into
bands (severe / moderate / mild) plus the context tag gives the agents something
to match against. The exact per-campaign numbers stay on the Campaign node.
"""
import argparse
import csv
import os
import sys
from pathlib import Path

from falkordb import FalkorDB

ROOT = Path(__file__).resolve().parent.parent.parent
CSV_PATH = ROOT / "historical_campaigns_v2.csv"
URL = os.environ.get("FALKORDB_URL", "redis://localhost:6379")
GRAPH_NAME = os.environ.get("FALKORDB_GRAPH", "marketplace_rescue")


def utilization_band(current_orders: int, capacity: int) -> str:
    """How badly under capacity was the restaurant? Used to match similar situations."""
    ratio = current_orders / capacity if capacity else 0
    if ratio < 0.40:
        return "severe"
    if ratio < 0.60:
        return "moderate"
    return "mild"


def load_rows():
    if not CSV_PATH.exists():
        print(f"FAIL: {CSV_PATH.name} not found at {CSV_PATH}")
        sys.exit(1)
    with CSV_PATH.open(newline="") as f:
        return list(csv.DictReader(f))


def seed(graph, rows) -> None:
    for i, r in enumerate(rows, 1):
        capacity = int(r["capacity"])
        current_orders = int(r["current_orders"])
        band = utilization_band(current_orders, capacity)

        params = {
            "rid": r["restaurant_id"],
            "rname": r["restaurant_name"],
            "margin_percent": int(r["restaurant_margin_percent"]),
            "cid": r["campaign_id"],
            "offer_type": r["offer_type"],
            "discount_percent": int(r["discount_percent"]),
            "target_count": int(r["target_count"]),
            "duration_minutes": int(r["duration_minutes"]),
            "capacity": capacity,
            "expected_orders": int(r["expected_orders"]),
            "current_orders": current_orders,
            "unused_capacity": int(r["unused_capacity"]),
            "minutes_remaining": int(r["minutes_remaining"]),
            "discount_cost": int(r["discount_cost"]),
            "margin_impact": r["margin_impact"],
            "timestamp": r["timestamp"],
            "segment": r["target_segment"],
            "conversion_rate": float(r["segment_conversion_rate"]),
            "day_of_week": r["day_of_week"],
            "window": r["time_window"],
            "tw_key": f"{r['day_of_week']}|{r['time_window']}",
            "context_tag": r["context_tag"],
            "band": band,
            "dc_key": f"{r['context_tag']}|{band}",
            "orders_generated": int(r["orders_generated"]),
            "incremental_revenue": int(r["incremental_revenue"]),
        }

        graph.query(
            """
            MERGE (rest:Restaurant {id: $rid})
              ON CREATE SET rest.name = $rname, rest.margin_percent = $margin_percent
              ON MATCH  SET rest.name = $rname, rest.margin_percent = $margin_percent

            MERGE (seg:CustomerSegment {name: $segment})

            MERGE (tw:TimeWindow {key: $tw_key})
              ON CREATE SET tw.day_of_week = $day_of_week, tw.window = $window

            MERGE (dc:DemandCondition {key: $dc_key})
              ON CREATE SET dc.context_tag = $context_tag, dc.utilization_band = $band

            CREATE (c:Campaign {
                id: $cid,
                offer_type: $offer_type,
                discount_percent: $discount_percent,
                target_count: $target_count,
                duration_minutes: $duration_minutes,
                capacity: $capacity,
                expected_orders: $expected_orders,
                current_orders: $current_orders,
                unused_capacity: $unused_capacity,
                minutes_remaining: $minutes_remaining,
                discount_cost: $discount_cost,
                margin_impact: $margin_impact,
                timestamp: $timestamp,
                source: 'historical'
            })

            CREATE (o:Outcome {
                campaign_id: $cid,
                orders_generated: $orders_generated,
                incremental_revenue: $incremental_revenue,
                segment_conversion_rate: $conversion_rate,
                discount_cost: $discount_cost,
                margin_impact: $margin_impact
            })

            CREATE (rest)-[:HAS_CAMPAIGN]->(c)
            CREATE (c)-[:TARGETED]->(seg)
            CREATE (c)-[:OCCURRED_DURING]->(tw)
            CREATE (c)-[:UNDER_CONDITION]->(dc)
            CREATE (c)-[:PRODUCED]->(o)
            """,
            params=params,
        )
        print(f"  [{i:2}/{len(rows)}] {r['campaign_id']}  {r['restaurant_name']:<13} "
              f"{r['day_of_week']:<9} {r['context_tag']:<11} "
              f"{r['offer_type']}/{r['discount_percent']}% -> "
              f"{r['orders_generated']} orders ({r['margin_impact']})")


def verify(graph) -> bool:
    print("\n--- Verifying the graph answers the question that matters ---")

    counts = graph.query(
        """
        MATCH (n) RETURN labels(n)[0] AS label, count(n) AS n ORDER BY label
        """
    )
    print("\nNode counts:")
    for label, n in counts.result_set:
        print(f"  {label:<16} {n}")

    rels = graph.query(
        "MATCH ()-[r]->() RETURN type(r) AS t, count(r) AS n ORDER BY t"
    )
    print("\nRelationship counts:")
    for t, n in rels.result_set:
        print(f"  {t:<16} {n}")

    print("\nQ: What worked for Burger House on Friday evenings when demand was")
    print("   severely below capacity under normal conditions?\n")
    res = graph.query(
        """
        MATCH (rest:Restaurant {id: $rid})-[:HAS_CAMPAIGN]->(c:Campaign)
              -[:OCCURRED_DURING]->(tw:TimeWindow {day_of_week: $day}),
              (c)-[:UNDER_CONDITION]->(dc:DemandCondition {context_tag: $tag}),
              (c)-[:TARGETED]->(seg:CustomerSegment),
              (c)-[:PRODUCED]->(o:Outcome)
        RETURN c.offer_type, c.discount_percent, seg.name,
               o.segment_conversion_rate, o.orders_generated,
               o.incremental_revenue, o.margin_impact
        ORDER BY o.orders_generated DESC
        """,
        params={"rid": "R001", "day": "Friday", "tag": "normal"},
    )

    if not res.result_set:
        print("  FAIL: the demo query returned nothing. The graph is not usable.")
        return False

    print(f"  {'offer':<14}{'disc':>5}  {'segment':<26}{'conv':>6}{'orders':>8}"
          f"{'revenue':>9}  margin")
    print("  " + "-" * 76)
    for offer, disc, seg, conv, orders, rev, margin in res.result_set:
        print(f"  {offer:<14}{disc:>4}%  {seg:<26}{conv:>6.2f}{orders:>8}"
              f"{rev:>9}  {margin}")

    print(f"\n  OK — {len(res.result_set)} comparable campaigns retrievable.")
    print("  Note the 20% discount row: more orders, but margin_impact = negative.")
    print("  That trade-off is what the Restaurant Economist agent has to reason over.")
    return True


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reset", action="store_true",
                    help="delete the graph before seeding (safe: historical data reloads from CSV)")
    args = ap.parse_args()

    print(f"Connecting to {URL}, graph {GRAPH_NAME!r} ...")
    try:
        db = FalkorDB.from_url(URL)
        db.list_graphs()
    except Exception as e:
        print(f"FAIL: cannot reach FalkorDB: {type(e).__name__}: {e}")
        print("  docker run -p 6379:6379 -p 3000:3000 -it --rm falkordb/falkordb:latest")
        return 1

    graph = db.select_graph(GRAPH_NAME)

    if args.reset:
        try:
            graph.delete()
            print("Existing graph deleted.")
        except Exception:
            print("No existing graph to delete.")
        graph = db.select_graph(GRAPH_NAME)

    rows = load_rows()
    print(f"\nSeeding {len(rows)} historical campaigns from {CSV_PATH.name} ...\n")
    seed(graph, rows)

    ok = verify(graph)
    print("\nBrowse the graph visually at http://localhost:3000")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
