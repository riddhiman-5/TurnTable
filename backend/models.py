"""Shared data shapes. Kept deliberately small."""
from dataclasses import dataclass, asdict, field
from typing import Any, Literal, Optional

from pydantic import BaseModel


# ---------------------------------------------------------------- live events
@dataclass
class MarketplaceEvent:
    """Published to and consumed from LaserData. Must stay a plain dataclass —
    laser_sdk binds it via cls= for typed encode/decode."""
    restaurant_id: str
    event_type: str          # ORDER_CREATED | CAPACITY_UPDATE | DEMAND_UPDATE | TIME_UPDATE
    order_count: int
    capacity: int
    expected_orders: int
    minutes_remaining: int
    day_of_week: str
    time_window: str
    context_tag: str
    timestamp: str

    def to_dict(self) -> dict:
        return asdict(self)


# ---------------------------------------------------------------- opportunity
class Opportunity(BaseModel):
    restaurant_id: str
    restaurant_name: str = ""
    opportunity_type: str = "unused_capacity"
    detected: bool
    urgency: Literal["low", "medium", "high", "none"] = "none"
    capacity: int = 0
    current_orders: int = 0
    expected_orders: int = 0
    unused_capacity: int = 0
    shortfall_vs_expected: int = 0
    minutes_remaining: int = 0
    day_of_week: str = ""
    time_window: str = ""
    context_tag: str = "normal"
    reasons: list[str] = []
    blocked_by: list[str] = []


# ---------------------------------------------------------------- memory
class HistoricalCampaign(BaseModel):
    campaign_id: str
    offer_type: str
    discount_percent: int
    target_segment: str
    conversion_rate: float
    target_count: int
    duration_minutes: int
    orders_generated: int
    incremental_revenue: int
    discount_cost: int
    margin_impact: str
    context_tag: str
    utilization_band: str
    timestamp: str
    source: str = "historical"


class MemoryResult(BaseModel):
    restaurant_id: str
    restaurant_name: str
    margin_percent: int
    match_count: int
    campaigns: list[HistoricalCampaign]
    segment_performance: list[dict[str, Any]]
    best: Optional[HistoricalCampaign] = None
    narrative: str = ""


# ---------------------------------------------------------------- decisions
class DemandDecision(BaseModel):
    segment: str
    target_count: int
    confidence: float
    reason: str


class EconomistDecision(BaseModel):
    discount_percent: int
    duration_minutes: int
    expected_orders: int
    reason: str


class StrategistDecision(BaseModel):
    action: str
    discount_percent: int
    target_segment: str
    target_count: int
    duration_minutes: int
    expected_orders: int
    reason: str


class AnalysisResult(BaseModel):
    opportunity: Opportunity
    memory: MemoryResult
    demand: DemandDecision
    economics: EconomistDecision
    decision: StrategistDecision
    agent_source: str = "guild"


# ---------------------------------------------------------------- outcome
class Outcome(BaseModel):
    campaign_id: str
    rocketride_status: str
    rocketride_token: str = ""
    orders_generated: int
    incremental_revenue: int
    discount_cost: int
    net_revenue: int
    # What the restaurant actually keeps: revenue x (margin - discount).
    # This is the number the margin_impact column is really about, and the one
    # that makes a deeper discount the wrong answer.
    restaurant_profit: int
    capacity_recovered_percent: int
    margin_impact: str
    order_trickle: list[int] = []
    written_to_memory: bool = False
    # Customer push copy generated inside the RocketRide pipeline, when the
    # LLM variant is in use. Empty on the plain acknowledgement pipeline.
    generated_copy: str = ""
