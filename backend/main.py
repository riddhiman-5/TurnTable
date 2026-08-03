"""
Marketplace Rescue — FastAPI backend.

The browser never talks to a sponsor service and never sees a credential.
Every sponsor failure surfaces as a real HTTP error with a real message; nothing
is faked or silently substituted.

Run:  uvicorn backend.main:app --reload --port 8000
"""
from __future__ import annotations

import contextlib
import logging
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend import config
from backend.models import AnalysisResult, Opportunity, Outcome
from backend.opportunity import detector, outcome as outcome_calc
from backend.services import falkordb_service as memory
from backend.services import guild_service as agents
from backend.services import laserdata_service as laser

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
log = logging.getLogger("marketplace-rescue")

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"

# Cache of the last analysis, so /api/rescue doesn't re-run the agents.
_last_analysis: dict[str, AnalysisResult] = {}


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        laser.start_consumer()
        log.info("LaserData consumer started")
    except laser.StreamUnavailable as e:
        log.warning("LaserData consumer not started: %s", e)
    yield
    await laser.stop_consumer()


app = FastAPI(title="Marketplace Rescue", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"],
)


# ------------------------------------------------------------------- health
@app.get("/api/health")
async def health():
    """Per-sponsor status. Used by the UI to show what's actually up."""
    out: dict = {}

    try:
        out["falkordb"] = memory.health()
    except Exception as e:
        out["falkordb"] = {"ok": False, "error": str(e)}

    out["laserdata"] = {
        "ok": laser.is_connected(),
        "stream": f"{config.LASER_STREAM}/{config.LASER_TOPIC}",
        "configured": bool(config.LASER_CONNECTION_STRING),
        "restaurants_seen": list(laser._latest.keys()),
    }

    try:
        agents.preflight()
        out["guild"] = {"ok": True, "agents": list(config.GUILD_AGENTS)}
    except Exception as e:
        out["guild"] = {"ok": False, "error": str(e)}

    try:
        from backend.services import rocketride_service as action
        out["rocketride"] = await action.health()
    except Exception as e:
        out["rocketride"] = {"ok": False, "error": str(e)}

    out["all_ok"] = all(v.get("ok") for v in out.values() if isinstance(v, dict))
    return out


# -------------------------------------------------------------- live status
@app.get("/api/live-status")
async def live_status(restaurant_id: str = config.DEMO_RESTAURANT_ID):
    ev = laser.latest(restaurant_id)
    if ev is None:
        raise HTTPException(
            status_code=503,
            detail=("No live events received yet. Start the producer: "
                    "python3 backend/data/simulator.py"),
        )
    return {"event": ev.to_dict(), "source": "laserdata"}


@app.get("/api/restaurants")
async def restaurants():
    try:
        return {"restaurants": [memory.restaurant(config.DEMO_RESTAURANT_ID)]}
    except memory.MemoryUnavailable as e:
        raise HTTPException(status_code=503, detail=str(e))


# ------------------------------------------------------------- opportunities
@app.get("/api/opportunities/{restaurant_id}", response_model=Opportunity)
async def opportunities(restaurant_id: str):
    ev = laser.latest(restaurant_id)
    if ev is None:
        raise HTTPException(
            status_code=503,
            detail=("No live signal for this restaurant. LaserData has not "
                    "delivered any events — start backend/data/simulator.py"),
        )
    try:
        name = memory.restaurant(restaurant_id)["name"]
    except memory.MemoryUnavailable:
        name = ""
    return detector.detect(ev, restaurant_name=name)


# -------------------------------------------------------------------- analyze
@app.post("/api/analyze", response_model=AnalysisResult)
async def analyze(restaurant_id: str = config.DEMO_RESTAURANT_ID):
    """LIVE SIGNAL -> MEMORY -> AGENTS. Stops short of acting."""
    ev = laser.latest(restaurant_id)
    if ev is None:
        raise HTTPException(status_code=503, detail="No live signal from LaserData yet.")

    try:
        name = memory.restaurant(restaurant_id)["name"]
    except memory.MemoryUnavailable as e:
        raise HTTPException(status_code=503, detail=f"Memory layer: {e}")

    opp = detector.detect(ev, restaurant_name=name)
    if not opp.detected:
        raise HTTPException(
            status_code=409,
            detail=f"No actionable opportunity: {'; '.join(opp.blocked_by)}",
        )

    try:
        mem = memory.recall(opp)
    except memory.MemoryUnavailable as e:
        raise HTTPException(status_code=503, detail=f"Memory layer: {e}")

    if mem.match_count < config.MIN_HISTORICAL_MATCHES:
        raise HTTPException(
            status_code=409,
            detail=(f"Only {mem.match_count} comparable campaigns in memory "
                    f"(need {config.MIN_HISTORICAL_MATCHES}). Seed the graph: "
                    f"python3 backend/data/seed_falkordb.py --reset"),
        )

    try:
        demand, economics, decision = await agents.decide(opp, mem)
    except agents.AgentsUnavailable as e:
        raise HTTPException(status_code=503, detail=f"Guild agents: {e}")

    result = AnalysisResult(opportunity=opp, memory=mem, demand=demand,
                            economics=economics, decision=decision)
    _last_analysis[restaurant_id] = result
    return result


# --------------------------------------------------------------------- rescue
@app.post("/api/rescue", response_model=Outcome)
async def rescue(restaurant_id: str = config.DEMO_RESTAURANT_ID,
                 target_count: int | None = None):
    """ACTION -> OUTCOME -> MEMORY UPDATE.

    `target_count` lets either side widen or narrow the delivery radius before
    releasing. The agents propose a reach; the humans own the final number, and
    whatever they choose is what RocketRide executes and what memory records.
    """
    analysis = _last_analysis.get(restaurant_id)
    if analysis is None:
        raise HTTPException(status_code=409,
                            detail="Run POST /api/analyze first.")

    if target_count is not None:
        if target_count < 1:
            raise HTTPException(status_code=400, detail="target_count must be positive")
        log.info("Reach overridden by operator: %s -> %s",
                 analysis.decision.target_count, target_count)
        analysis.decision.target_count = target_count

    try:
        from backend.services import rocketride_service as action
        execution = await action.launch_offer(restaurant_id, analysis.decision)
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"RocketRide: {e}")

    result = outcome_calc.simulate(
        opp=analysis.opportunity,
        memory=analysis.memory,
        decision=analysis.decision,
        campaign_id=execution["campaign_id"],
        rocketride_status=execution["status"],
        rocketride_token=execution.get("token", ""),
    )
    result.generated_copy = execution.get("generated_copy", "")

    try:
        memory.remember(analysis.opportunity, analysis.decision, result)
        result.written_to_memory = True
        log.info("Campaign %s written back to FalkorDB", result.campaign_id)
    except memory.MemoryUnavailable as e:
        log.error("Memory write-back failed: %s", e)
        raise HTTPException(
            status_code=503,
            detail=(f"Offer executed as {result.campaign_id} but the outcome could "
                    f"NOT be written to memory: {e}"),
        )

    return result


@app.get("/api/campaign/{campaign_id}")
async def campaign(campaign_id: str):
    """Read a campaign back out of the graph — proves the write really landed."""
    try:
        g = memory._graph()
    except memory.MemoryUnavailable as e:
        raise HTTPException(status_code=503, detail=str(e))

    res = g.query(
        """
        MATCH (c:Campaign {id: $cid})-[:PRODUCED]->(o:Outcome),
              (c)-[:TARGETED]->(s:CustomerSegment)
        RETURN c.discount_percent, s.name, c.target_count, c.source,
               o.orders_generated, o.incremental_revenue, o.margin_impact, c.timestamp
        """,
        params={"cid": campaign_id},
    )
    if not res.result_set:
        raise HTTPException(status_code=404, detail=f"No campaign {campaign_id}")
    d, seg, tc, src, orders, rev, margin, ts = res.result_set[0]
    return {"campaign_id": campaign_id, "discount_percent": d, "target_segment": seg,
            "target_count": tc, "source": src, "orders_generated": orders,
            "incremental_revenue": rev, "margin_impact": margin, "timestamp": ts,
            "read_from": "falkordb"}


# ------------------------------------------------------------------- frontend
if FRONTEND.exists():
    app.mount("/static", StaticFiles(directory=FRONTEND), name="static")

    @app.get("/")
    async def index():
        return FileResponse(FRONTEND / "index.html")
