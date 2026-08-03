"""
Outcome simulation.

The offer itself is simulated — there is no real delivery marketplace here. But
the numbers are derived from the restaurant's own history in FalkorDB rather
than invented, and the calculation is deterministic so the demo is repeatable.

Method:
  conversion   = historical conversion rate for the chosen segment
  orders       = round(target_count * conversion), capped by unused capacity
  revenue      = orders * historical average order value for this restaurant
  discount_cost= revenue * discount_percent / 100
  margin_impact= restaurant margin minus discount, bucketed

The discount_cost formula was reverse-engineered from the seed data and matches
it: campaign C-2001 has revenue 387 at 15% and discount_cost 58 (387 * .15 = 58).
"""
from __future__ import annotations

from backend.models import MemoryResult, Opportunity, Outcome, StrategistDecision

DEFAULT_ORDER_VALUE = 12.5


def average_order_value(memory: MemoryResult) -> float:
    """Revenue per order, averaged over this restaurant's real campaigns."""
    pairs = [(c.incremental_revenue, c.orders_generated)
             for c in memory.campaigns if c.orders_generated > 0]
    if not pairs:
        return DEFAULT_ORDER_VALUE
    return sum(r for r, _ in pairs) / sum(o for _, o in pairs)


def segment_conversion(memory: MemoryResult, segment: str, discount_percent: int) -> float:
    """Historical conversion for this segment, nudged by discount depth.

    Prefers campaigns at the same discount level; falls back to the segment
    average, then to the overall average.
    """
    same = [c.conversion_rate for c in memory.campaigns
            if c.target_segment == segment and c.discount_percent == discount_percent]
    if same:
        return sum(same) / len(same)

    seg = [c.conversion_rate for c in memory.campaigns if c.target_segment == segment]
    if seg:
        base = sum(seg) / len(seg)
        # Deeper discounts convert slightly better; shallower slightly worse.
        ref = sum(c.discount_percent for c in memory.campaigns
                  if c.target_segment == segment) / len(seg)
        return max(0.005, base + (discount_percent - ref) * 0.004)

    for perf in memory.segment_performance:
        if perf["segment"] == segment:
            return float(perf["avg_conversion_rate"])
    return 0.05


def margin_impact_of(margin_percent: int, discount_percent: int) -> str:
    """Bucketing tuned to reproduce the seed data's own labels.

    Burger House at 22% margin: 15% discount -> net 7 -> positive (matches CSV);
    20% discount -> net 2 -> negative (matches CSV).
    """
    net = margin_percent - discount_percent
    if net >= 6:
        return "positive"
    if net >= 3:
        return "neutral"
    return "negative"


def simulate(opp: Opportunity, memory: MemoryResult,
             decision: StrategistDecision, campaign_id: str,
             rocketride_status: str, rocketride_token: str = "") -> Outcome:
    conversion = segment_conversion(memory, decision.target_segment,
                                    decision.discount_percent)
    raw_orders = decision.target_count * conversion
    orders = int(round(raw_orders))
    orders = max(0, min(orders, opp.unused_capacity))

    aov = average_order_value(memory)
    revenue = int(round(orders * aov))
    discount_cost = int(round(revenue * decision.discount_percent / 100))
    net_revenue = revenue - discount_cost

    # The number that decides whether this was worth doing.
    #
    # Gross revenue always rises with a deeper discount — more orders at a lower
    # price still adds up. What shrinks is the slice the restaurant keeps. The
    # discount comes out of the restaurant's margin, so at 22% margin a 20%
    # discount leaves 2 points; a 15% discount leaves 7. That is why the seed
    # data labels 20% campaigns margin-negative despite their better conversion,
    # and it is the whole argument the Restaurant Economist agent has to make.
    retained_margin = max(memory.margin_percent - decision.discount_percent, 0)
    restaurant_profit = int(round(revenue * retained_margin / 100))

    capacity_recovered = int(round(100 * orders / opp.unused_capacity)) \
        if opp.unused_capacity else 0

    return Outcome(
        campaign_id=campaign_id,
        rocketride_status=rocketride_status,
        rocketride_token=rocketride_token,
        orders_generated=orders,
        incremental_revenue=revenue,
        discount_cost=discount_cost,
        net_revenue=net_revenue,
        restaurant_profit=restaurant_profit,
        capacity_recovered_percent=capacity_recovered,
        margin_impact=margin_impact_of(memory.margin_percent,
                                       decision.discount_percent),
        order_trickle=trickle(orders),
    )


def trickle(total: int, steps: int = 5) -> list[int]:
    """Cumulative order counts for the UI to animate. Front-loaded, like real
    offer redemption. Always ends exactly at `total`."""
    if total <= 0:
        return [0]
    weights = [0.10, 0.30, 0.55, 0.80, 1.0][:steps]
    out = [int(round(total * w)) for w in weights]
    out[-1] = total
    # keep it monotonic
    for i in range(1, len(out)):
        out[i] = max(out[i], out[i - 1])
    return out
