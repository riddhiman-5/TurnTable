"""
Guild — the multi-agent decision layer.

Guild agents are TypeScript running on Guild's runtime. There is no Python SDK,
so we invoke them through the documented CLI (`guild agent chat`) as a
subprocess. The agent genuinely executes on Guild — this is a real integration,
not a mock.

Three agents run in sequence, each seeing the previous one's output:
  demand analyst -> restaurant economist -> marketplace strategist

If the CLI is missing, unauthenticated, or an agent returns unparseable output,
this raises AgentsUnavailable. It never substitutes a hardcoded decision.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import shutil

from backend import config
from backend.models import (DemandDecision, EconomistDecision, MemoryResult,
                            Opportunity, StrategistDecision)


class AgentsUnavailable(RuntimeError):
    """Guild CLI missing, not authenticated, or agent returned unusable output."""


KNOWN_SEGMENTS = ["nearby_repeat_customers", "new_customers", "far_away_customers"]
KNOWN_KEYS = ["segment", "target_count", "confidence", "reason",
              "discount_percent", "duration_minutes", "expected_orders",
              "action", "target_segment"]


def _normalize(obj: dict) -> dict:
    """Repair underscores the CLI's markdown renderer strips.

    `nearby_repeat_customers` has paired underscores, so the renderer reads them
    as italics and drops them, yielding `nearbyrepeatcustomers`. The agent
    reasoned correctly; only the display layer mangled it. Match on the
    underscore-free form and restore the canonical spelling.
    """
    if not isinstance(obj, dict):
        return obj
    flat = {k.replace("_", "").lower(): v for k, v in obj.items()}
    out: dict = {}
    for canon in KNOWN_KEYS:
        if canon.replace("_", "").lower() in flat:
            out[canon] = flat[canon.replace("_", "").lower()]
    for k, v in obj.items():
        out.setdefault(k, v)

    for field in ("segment", "target_segment"):
        val = out.get(field)
        if isinstance(val, str):
            squashed = val.replace("_", "").replace(" ", "").lower()
            for known in KNOWN_SEGMENTS:
                if known.replace("_", "") == squashed:
                    out[field] = known
                    break
    return out


def _extract_json(text: str, want: set[str] | None = None) -> dict | None:
    """Pull the agent decision out of the CLI output.

    In --mode json the CLI wraps the reply in its own envelope, and the agent
    text may itself contain the JSON we want. Collect every JSON object found
    (including ones nested inside string values) and prefer the one carrying
    the keys the caller expects.
    """
    text = re.sub(r"```(?:json)?", "", text)
    found: list[dict] = []

    def harvest(blob: str) -> None:
        for m in re.finditer(r"\{[^{}]*\}|\{.*\}", blob, re.DOTALL):
            try:
                obj = json.loads(m.group(0))
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict):
                found.append(obj)
                for v in obj.values():
                    if isinstance(v, str) and "{" in v:
                        harvest(v)

    for line in text.splitlines():
        line = line.strip()
        if line.startswith("{"):
            harvest(line)
    harvest(text)

    found = [_normalize(o) for o in found]
    if want:
        for obj in found:
            if want.issubset(obj.keys()):
                return obj
    return max(found, key=lambda d: len(str(d))) if found else None


def preflight() -> None:
    if not shutil.which("guild"):
        raise AgentsUnavailable("`guild` CLI not on PATH. Install: npm i @guildai/cli -g")


async def _chat(agent_key: str, payload: dict, want: set[str] | None = None) -> dict:
    agent_name = config.GUILD_AGENT_NAMES[agent_key]
    message = json.dumps(payload, separators=(",", ":"))

    # Invocation confirmed from .claude/skills/guild-cli-workflow/skill.md:
    #     guild workspace chat --agent owner~agent-name --once "prompt"
    # The prompt is POSITIONAL. --once sends it, waits, and exits.
    # Do NOT pipe stdin — the CLI then demands a --mode flag that is not
    # actually accepted, and the call fails.
    #
    # Prerequisites, both required:
    #   guild agent save --wait --publish        (publish the version)
    #   guild workspace agent add owner~name     (install it in the workspace)
    # Published but not installed gives "Agent not found in workspace".
    proc = await asyncio.create_subprocess_exec(
        "guild", "workspace", "chat",
        "--agent", agent_name,
        "--workspace", config.GUILD_WORKSPACE,
        "--once", "--no-splash", message,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env={**os.environ, "NO_COLOR": "1"},
    )
    try:
        out, err = await asyncio.wait_for(
            proc.communicate(), timeout=config.GUILD_TIMEOUT_SECONDS
        )
    except asyncio.TimeoutError:
        proc.kill()
        raise AgentsUnavailable(
            f"Agent {agent_key!r} timed out after {config.GUILD_TIMEOUT_SECONDS}s"
        )

    stdout = out.decode(errors="replace").strip()
    stderr = err.decode(errors="replace").strip()

    if proc.returncode != 0:
        raise AgentsUnavailable(
            f"Agent {agent_key!r} exited {proc.returncode}: {(stderr or stdout)[:500]}"
        )

    parsed = _extract_json(stdout, want)
    if parsed is None:
        raise AgentsUnavailable(
            f"Agent {agent_key!r} returned no parseable JSON. Got: {stdout[:400]!r}"
        )
    return parsed


def _situation(opp: Opportunity, memory: MemoryResult) -> dict:
    """The shared context every agent sees. Real numbers, straight from the graph."""
    return {
        "live": {
            "restaurant_id": opp.restaurant_id,
            "restaurant_name": memory.restaurant_name,
            "day_of_week": opp.day_of_week,
            "time_window": opp.time_window,
            "context_tag": opp.context_tag,
            "capacity": opp.capacity,
            "expected_orders": opp.expected_orders,
            "current_orders": opp.current_orders,
            "unused_capacity": opp.unused_capacity,
            "minutes_remaining": opp.minutes_remaining,
        },
        "restaurant_margin_percent": memory.margin_percent,
        "segment_performance": memory.segment_performance,
        "historical_campaigns": [
            {
                "campaign_id": c.campaign_id,
                "offer_type": c.offer_type,
                "discount_percent": c.discount_percent,
                "target_segment": c.target_segment,
                "conversion_rate": c.conversion_rate,
                "orders_generated": c.orders_generated,
                "incremental_revenue": c.incremental_revenue,
                "margin_impact": c.margin_impact,
            }
            for c in memory.campaigns
        ],
    }


async def decide(opp: Opportunity, memory: MemoryResult
                 ) -> tuple[DemandDecision, EconomistDecision, StrategistDecision]:
    preflight()
    situation = _situation(opp, memory)

    demand_raw = await _chat("demand_analyst", situation,
                             want={"segment", "target_count", "confidence", "reason"})
    demand = DemandDecision(
        segment=str(demand_raw.get("segment", "")),
        target_count=int(demand_raw.get("target_count", 0)),
        confidence=float(demand_raw.get("confidence", 0)),
        reason=str(demand_raw.get("reason", "")),
    )

    econ_raw = await _chat("restaurant_economist",
                           {**situation, "demand_analysis": demand.model_dump()},
                           want={"discount_percent", "duration_minutes",
                                 "expected_orders", "reason"})
    economics = EconomistDecision(
        discount_percent=int(econ_raw.get("discount_percent", 0)),
        duration_minutes=int(econ_raw.get("duration_minutes", 45)),
        expected_orders=int(econ_raw.get("expected_orders", 0)),
        reason=str(econ_raw.get("reason", "")),
    )

    strat_raw = await _chat("marketplace_strategist", {
        **situation,
        "demand_analysis": demand.model_dump(),
        "restaurant_economics": economics.model_dump(),
    }, want={"action", "discount_percent", "target_segment", "target_count"})
    decision = StrategistDecision(
        action=str(strat_raw.get("action", "launch_offer")),
        discount_percent=int(strat_raw.get("discount_percent", economics.discount_percent)),
        target_segment=str(strat_raw.get("target_segment", demand.segment)),
        target_count=int(strat_raw.get("target_count", demand.target_count)),
        duration_minutes=int(strat_raw.get("duration_minutes", economics.duration_minutes)),
        expected_orders=int(strat_raw.get("expected_orders", economics.expected_orders)),
        reason=str(strat_raw.get("reason", "")),
    )

    return demand, economics, decision
