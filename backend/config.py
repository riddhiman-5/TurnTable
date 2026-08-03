"""Central configuration. Reads .env once. Never prints secrets."""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

# --- FalkorDB (memory) ---
FALKORDB_URL = os.getenv("FALKORDB_URL", "redis://localhost:6379")
FALKORDB_GRAPH = os.getenv("FALKORDB_GRAPH", "marketplace_rescue")

# --- LaserData (live stream) ---
LASER_CONNECTION_STRING = os.getenv("LASER_CONNECTION_STRING", "").strip()
LASER_STREAM = os.getenv("LASER_STREAM", "marketplace")
# A Laser topic is typed by the dataclass bound with cls=. Mixing schemas on one
# topic causes TypedDecodeError on read. If you change MarketplaceEvent's fields,
# bump this name rather than trying to read old records with a new shape.
LASER_TOPIC = os.getenv("LASER_TOPIC", "events-v2")

# --- RocketRide (action) ---
# The SDK reads ROCKETRIDE_APIKEY. Accept the other spelling and normalise.
if not os.getenv("ROCKETRIDE_APIKEY") and os.getenv("ROCKETRIDE_API_KEY"):
    os.environ["ROCKETRIDE_APIKEY"] = os.environ["ROCKETRIDE_API_KEY"]
# api.rocketride.ai is the engine endpoint. cloud.rocketride.ai is the web
# console — pointing a client at it fails the WebSocket upgrade with HTTP 200.
ROCKETRIDE_URI = os.getenv("ROCKETRIDE_URI", "https://api.rocketride.ai")
ROCKETRIDE_APIKEY = os.getenv("ROCKETRIDE_APIKEY", "").strip()
# Two pipelines ship. The default is a plain execute-and-acknowledge. Set
# ROCKETRIDE_PIPELINE=launch_marketplace_offer_llm.json to use the version that
# generates the customer push copy inside RocketRide via an Anthropic node —
# that one needs ROCKETRIDE_ANTHROPIC_KEY set (an sk-ant-... key).
ROCKETRIDE_PIPELINE = ROOT / "rocketride" / os.getenv(
    "ROCKETRIDE_PIPELINE", "launch_marketplace_offer.json")

# --- Guild (agents) ---
GUILD_AGENTS_DIR = ROOT / "guild-agents"
GUILD_AGENTS = {
    "demand_analyst": GUILD_AGENTS_DIR / "demand-analyst",
    "restaurant_economist": GUILD_AGENTS_DIR / "restaurant-economist",
    "marketplace_strategist": GUILD_AGENTS_DIR / "marketplace-strategist",
}
GUILD_TIMEOUT_SECONDS = int(os.getenv("GUILD_TIMEOUT_SECONDS", "180"))

# Agents are invoked as PUBLISHED agents in a workspace, not as local directories.
# Confirmed from .claude/skills/guild-cli-workflow/skill.md:
#     guild workspace chat --agent owner~agent-name --once "prompt"
# The prompt is positional and --once makes it non-interactive. This also skips
# the ~30s local rebuild that `guild agent chat` triggers every call.
GUILD_OWNER = os.getenv("GUILD_OWNER", "riddhiman5")
GUILD_WORKSPACE = os.getenv("GUILD_WORKSPACE", f"{GUILD_OWNER}~marketplace-rescue")
GUILD_AGENT_NAMES = {
    "demand_analyst": f"{GUILD_OWNER}~demand-analyst",
    "restaurant_economist": f"{GUILD_OWNER}~restaurant-economist",
    "marketplace_strategist": f"{GUILD_OWNER}~marketplace-strategist",
}

# --- App ---
BACKEND_HOST = os.getenv("BACKEND_HOST", "127.0.0.1")
BACKEND_PORT = int(os.getenv("BACKEND_PORT", "8000"))
DEMO_RESTAURANT_ID = os.getenv("DEMO_RESTAURANT_ID", "R001")

# --- Opportunity detection thresholds (transparent, rules-based on purpose) ---
MIN_UNUSED_CAPACITY = int(os.getenv("MIN_UNUSED_CAPACITY", "25"))
MIN_SHORTFALL_RATIO = float(os.getenv("MIN_SHORTFALL_RATIO", "0.25"))
MAX_MINUTES_REMAINING = int(os.getenv("MAX_MINUTES_REMAINING", "60"))
MIN_MINUTES_REMAINING = int(os.getenv("MIN_MINUTES_REMAINING", "10"))
MIN_HISTORICAL_MATCHES = int(os.getenv("MIN_HISTORICAL_MATCHES", "2"))


def redacted(value: str) -> str:
    """For logging. Never log a raw credential."""
    if not value:
        return "(unset)"
    return f"{value[:3]}...{value[-2:]} ({len(value)} chars)"
