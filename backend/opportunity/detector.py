"""
Opportunity detection — deliberately rules-based, not ML.

The intelligence in this product lives in the graph memory and the agents. The
detector's only job is to notice, quickly and predictably, that a restaurant is
about to waste capacity. Transparent thresholds also mean the demo triggers
every time, which matters more than sophistication here.

An opportunity requires ALL of:
  1. meaningful unused capacity        (>= MIN_UNUSED_CAPACITY)
  2. demand well below expectation     (shortfall >= MIN_SHORTFALL_RATIO)
  3. a window short enough to matter   (<= MAX_MINUTES_REMAINING)
  4. still enough time to act          (>= MIN_MINUTES_REMAINING)
Historical evidence is checked separately, by the memory layer.
"""
from __future__ import annotations

from backend import config
from backend.models import MarketplaceEvent, Opportunity


def urgency_of(shortfall_ratio: float, minutes_remaining: int) -> str:
    if shortfall_ratio >= 0.50 and minutes_remaining <= 45:
        return "high"
    if shortfall_ratio >= 0.30:
        return "medium"
    return "low"


def detect(event: MarketplaceEvent, restaurant_name: str = "") -> Opportunity:
    capacity = event.capacity
    current = event.order_count
    expected = event.expected_orders or capacity

    unused_capacity = max(capacity - current, 0)
    shortfall = max(expected - current, 0)
    shortfall_ratio = (shortfall / expected) if expected else 0.0

    reasons: list[str] = []
    blocked: list[str] = []

    if unused_capacity >= config.MIN_UNUSED_CAPACITY:
        reasons.append(
            f"{unused_capacity} of {capacity} order slots unused "
            f"(threshold {config.MIN_UNUSED_CAPACITY})"
        )
    else:
        blocked.append(
            f"only {unused_capacity} unused slots, need {config.MIN_UNUSED_CAPACITY}"
        )

    if shortfall_ratio >= config.MIN_SHORTFALL_RATIO:
        reasons.append(
            f"running {shortfall_ratio:.0%} below the expected {expected} orders "
            f"for this window"
        )
    else:
        blocked.append(
            f"demand only {shortfall_ratio:.0%} below expectation, "
            f"need {config.MIN_SHORTFALL_RATIO:.0%}"
        )

    if event.minutes_remaining <= config.MAX_MINUTES_REMAINING:
        reasons.append(f"{event.minutes_remaining} minutes left in the window")
    else:
        blocked.append(
            f"{event.minutes_remaining} minutes left — too early to intervene"
        )

    if event.minutes_remaining >= config.MIN_MINUTES_REMAINING:
        reasons.append("enough time remains for an offer to convert")
    else:
        blocked.append(
            f"only {event.minutes_remaining} minutes left — too late to act"
        )

    detected = not blocked

    return Opportunity(
        restaurant_id=event.restaurant_id,
        restaurant_name=restaurant_name,
        detected=detected,
        urgency=urgency_of(shortfall_ratio, event.minutes_remaining) if detected else "none",
        capacity=capacity,
        current_orders=current,
        expected_orders=expected,
        unused_capacity=unused_capacity,
        shortfall_vs_expected=shortfall,
        minutes_remaining=event.minutes_remaining,
        day_of_week=event.day_of_week,
        time_window=event.time_window,
        context_tag=event.context_tag,
        reasons=reasons,
        blocked_by=blocked,
    )
