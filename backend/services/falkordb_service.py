"""
FalkorDB — the memory layer.

Two jobs:
  1. recall()  — given a live situation, find comparable past campaigns
  2. remember() — write the new campaign + outcome back, closing the loop

Never fabricates. If FalkorDB is unreachable, raises MemoryUnavailable and the
API surfaces a real error rather than inventing history.
"""
from __future__ import annotations

from datetime import datetime, timezone

from falkordb import FalkorDB

from backend import config
from backend.models import HistoricalCampaign, MemoryResult, Opportunity


class MemoryUnavailable(RuntimeError):
    """FalkorDB is not reachable or the graph is empty."""


def _graph():
    try:
        db = FalkorDB.from_url(config.FALKORDB_URL)
        db.list_graphs()
    except Exception as e:
        raise MemoryUnavailable(
            f"FalkorDB unreachable at {config.FALKORDB_URL}: {type(e).__name__}: {e}"
        ) from e
    return db.select_graph(config.FALKORDB_GRAPH)


def utilization_band(current_orders: int, capacity: int) -> str:
    ratio = current_orders / capacity if capacity else 0
    if ratio < 0.40:
        return "severe"
    if ratio < 0.60:
        return "moderate"
    return "mild"


def health() -> dict:
    g = _graph()
    res = g.query("MATCH (c:Campaign) RETURN count(c)")
    n = res.result_set[0][0] if res.result_set else 0
    return {"ok": True, "url": config.FALKORDB_URL,
            "graph": config.FALKORDB_GRAPH, "campaigns": n}


def restaurant(restaurant_id: str) -> dict:
    g = _graph()
    res = g.query(
        "MATCH (r:Restaurant {id: $rid}) RETURN r.name, r.margin_percent",
        params={"rid": restaurant_id},
    )
    if not res.result_set:
        raise MemoryUnavailable(f"No Restaurant node for {restaurant_id!r}. Run the seeder.")
    name, margin = res.result_set[0]
    return {"id": restaurant_id, "name": name, "margin_percent": margin}


# --------------------------------------------------------------------- recall
_RECALL = """
MATCH (rest:Restaurant {id: $rid})-[:HAS_CAMPAIGN]->(c:Campaign)
      -[:OCCURRED_DURING]->(tw:TimeWindow {day_of_week: $day}),
      (c)-[:UNDER_CONDITION]->(dc:DemandCondition),
      (c)-[:TARGETED]->(seg:CustomerSegment),
      (c)-[:PRODUCED]->(o:Outcome)
WHERE dc.context_tag = $tag
RETURN c.id, c.offer_type, c.discount_percent, seg.name,
       o.segment_conversion_rate, c.target_count, c.duration_minutes,
       o.orders_generated, o.incremental_revenue, o.discount_cost,
       o.margin_impact, dc.context_tag, dc.utilization_band, c.timestamp, c.source
ORDER BY o.orders_generated DESC
"""


def recall(opp: Opportunity) -> MemoryResult:
    """Find comparable historical campaigns for this live situation.

    Matches on restaurant + day of week + context tag. Deliberately NOT an exact
    match on order count — the whole point is generalising from similar
    situations to a new one.
    """
    g = _graph()
    meta = restaurant(opp.restaurant_id)

    res = g.query(_RECALL, params={
        "rid": opp.restaurant_id,
        "day": opp.day_of_week,
        "tag": opp.context_tag,
    })

    campaigns = [
        HistoricalCampaign(
            campaign_id=r[0], offer_type=r[1], discount_percent=r[2],
            target_segment=r[3], conversion_rate=r[4], target_count=r[5],
            duration_minutes=r[6], orders_generated=r[7], incremental_revenue=r[8],
            discount_cost=r[9], margin_impact=r[10], context_tag=r[11],
            utilization_band=r[12], timestamp=r[13], source=r[14] or "historical",
        )
        for r in res.result_set
    ]

    # Per-segment performance, straight from the graph. The Demand Analyst uses
    # these real numbers rather than guessing.
    seg_res = g.query(
        """
        MATCH (rest:Restaurant {id: $rid})-[:HAS_CAMPAIGN]->(c:Campaign)
              -[:TARGETED]->(seg:CustomerSegment),
              (c)-[:PRODUCED]->(o:Outcome)
        RETURN seg.name,
               avg(o.segment_conversion_rate),
               max(o.orders_generated),
               count(c)
        ORDER BY avg(o.segment_conversion_rate) DESC
        """,
        params={"rid": opp.restaurant_id},
    )
    segment_performance = [
        {"segment": r[0], "avg_conversion_rate": round(float(r[1]), 4),
         "best_orders": r[2], "campaign_count": r[3]}
        for r in seg_res.result_set
    ]

    # "Best" = most orders among campaigns that did NOT hurt margin.
    # This is the crux of the product: raw volume is not the objective.
    margin_safe = [c for c in campaigns if c.margin_impact in ("positive", "neutral")]
    best = margin_safe[0] if margin_safe else (campaigns[0] if campaigns else None)

    narrative = _narrate(meta, opp, campaigns, best)

    return MemoryResult(
        restaurant_id=opp.restaurant_id,
        restaurant_name=meta["name"],
        margin_percent=meta["margin_percent"],
        match_count=len(campaigns),
        campaigns=campaigns,
        segment_performance=segment_performance,
        best=best,
        narrative=narrative,
    )


def _narrate(meta, opp, campaigns, best) -> str:
    if not campaigns:
        return (f"No comparable campaigns found for {meta['name']} on "
                f"{opp.day_of_week} under '{opp.context_tag}' conditions.")
    parts = [
        f"{meta['name']} has {len(campaigns)} comparable {opp.day_of_week} "
        f"campaigns under '{opp.context_tag}' conditions."
    ]
    if best:
        parts.append(
            f"The strongest margin-safe result was campaign {best.campaign_id}: a "
            f"{best.discount_percent}% {best.offer_type.replace('_', ' ')} to "
            f"{best.target_segment.replace('_', ' ')}, which generated "
            f"{best.orders_generated} orders and ${best.incremental_revenue} "
            f"({best.margin_impact} margin impact)."
        )
    negatives = [c for c in campaigns if c.margin_impact == "negative"]
    if negatives:
        worst = max(negatives, key=lambda c: c.discount_percent)
        parts.append(
            f"Note: {worst.discount_percent}% discounts have been margin-negative "
            f"for this restaurant at {meta['margin_percent']}% margin, despite "
            f"converting at {worst.conversion_rate:.0%}."
        )
    return " ".join(parts)


# ------------------------------------------------------------------- remember
def remember(opp: Opportunity, decision, outcome) -> str:
    """Write the new campaign and its outcome back into the graph.

    This is what makes the loop close: the next recall() for a similar situation
    will find this campaign alongside the seeded history.
    """
    g = _graph()
    band = utilization_band(opp.current_orders, opp.capacity)
    now = datetime.now(timezone.utc).isoformat()

    g.query(
        """
        MERGE (rest:Restaurant {id: $rid})
        MERGE (seg:CustomerSegment {name: $segment})
        MERGE (tw:TimeWindow {key: $tw_key})
          ON CREATE SET tw.day_of_week = $day, tw.window = $window
        MERGE (dc:DemandCondition {key: $dc_key})
          ON CREATE SET dc.context_tag = $tag, dc.utilization_band = $band

        CREATE (c:Campaign {
            id: $cid, offer_type: 'discount',
            discount_percent: $discount, target_count: $target_count,
            duration_minutes: $duration, capacity: $capacity,
            expected_orders: $expected, current_orders: $current,
            unused_capacity: $unused, minutes_remaining: $minutes,
            discount_cost: $discount_cost, margin_impact: $margin_impact,
            timestamp: $ts, source: 'live'
        })
        CREATE (o:Outcome {
            campaign_id: $cid, orders_generated: $orders,
            incremental_revenue: $revenue, segment_conversion_rate: $conv,
            discount_cost: $discount_cost, margin_impact: $margin_impact
        })
        CREATE (rest)-[:HAS_CAMPAIGN]->(c)
        CREATE (c)-[:TARGETED]->(seg)
        CREATE (c)-[:OCCURRED_DURING]->(tw)
        CREATE (c)-[:UNDER_CONDITION]->(dc)
        CREATE (c)-[:PRODUCED]->(o)
        """,
        params={
            "rid": opp.restaurant_id,
            "cid": outcome.campaign_id,
            "segment": decision.target_segment,
            "tw_key": f"{opp.day_of_week}|{opp.time_window}",
            "day": opp.day_of_week, "window": opp.time_window,
            "dc_key": f"{opp.context_tag}|{band}",
            "tag": opp.context_tag, "band": band,
            "discount": decision.discount_percent,
            "target_count": decision.target_count,
            "duration": decision.duration_minutes,
            "capacity": opp.capacity, "expected": opp.expected_orders,
            "current": opp.current_orders, "unused": opp.unused_capacity,
            "minutes": opp.minutes_remaining,
            "discount_cost": outcome.discount_cost,
            "margin_impact": outcome.margin_impact,
            "orders": outcome.orders_generated,
            "revenue": outcome.incremental_revenue,
            "conv": round(outcome.orders_generated / decision.target_count, 4)
                    if decision.target_count else 0.0,
            "ts": now,
        },
    )
    return outcome.campaign_id
