# Marketplace Rescue — working agreement

You are the primary technical builder. Riddhiman is the product owner and does not have
a traditional programming background. Explain important decisions in plain English.

**Read `docs/SPONSOR_NOTES.md` and `HANDOFF.md` before writing any integration code.**
They contain API facts verified against official docs and by importing the actual
installed packages. If something isn't there, read the live documentation. Do not guess.

## Hard rules

1. **No faked integrations.** Every sponsor technology does real work in the demo path.
2. **No invented APIs.** Endpoints, package names, env var names, and SDK functions come
   from current docs or the installed SDK. Nowhere else.
3. **Current docs beat this repo.** If they contradict, docs win — say so out loud.
4. **Never ask for secrets in chat.** Name the service, the credential, where the docs
   say to get it, and where it goes. Then stop.
5. **Never print, log, echo, or commit a secret.**
6. **Failures surface.** Sponsor service down → clear error in the UI. Never substitute
   fake behaviour and claim success.
7. **Mocks in unit tests only.** Never in the demo path.

## Confirmed environment — verify, don't re-setup

| Service | State | Access |
|---|---|---|
| FalkorDB | running, local Docker | `redis://localhost:6379`, no auth. UI on :3000 |
| LaserData | running, local Laser Stack | `LASER_CONNECTION_STRING` in `.env` |
| Guild | CLI installed, `guild auth login` done | run `guild setup` in this folder first |
| RocketRide | Cloud mode (no arm64 Docker image) | `ROCKETRIDE_APIKEY` in `.env` |

**Python 3.11+ required.** `rocketride` claims 3.10 but imports `typing.NotRequired`,
which is 3.11+. Verified against rocketride 1.3.0.

**Env var name:** the RocketRide SDK reads `ROCKETRIDE_APIKEY`, not `ROCKETRIDE_API_KEY`.

**LaserData uses the Python SDK** (`pip install laser-sdk`), not the npm one. The macOS
universal2 wheel is confirmed, so the whole backend stays in one language.

## Data

Use **`historical_campaigns_v2.csv`** — 25 rows, the one with `context_tag`,
`segment_conversion_rate`, `restaurant_margin_percent`, and `margin_impact`.
`historical_campaigns.csv` is an older 20-row version without those columns. Ignore it.
Load as-is. Do not regenerate.

**The live demo event must not exist in the seed data.** Use R001 / Friday /
18:00-19:00 / normal / capacity 100 / current_orders 29 / minutes_remaining 38. No CSV
row has `current_orders = 29`, so the system genuinely reasons rather than replaying a
stored answer. If you change the scenario, re-check it against the CSV.

## Sequencing

Run the four verification scripts and get all four passing before building anything:

```
python3 scripts/test_falkordb.py
python3 scripts/test_laserdata.py
python3 scripts/test_rocketride.py
python3 scripts/test_guild.py
```

Then: seed history → opportunity detector → end-to-end wiring → frontend → demo script.
**No UI work until all four pass.**

## Sponsor roles — don't blur them

| Technology | Role |
|---|---|
| LaserData | live event stream **only** (Log primitive) |
| FalkorDB | persistent graph memory |
| Guild | multi-agent decision |
| RocketRide | workflow execution |

LaserData also ships Graph and Memory primitives. **Do not use them.** FalkorDB is the
memory layer; overlapping the two confuses the story for judges.

## The agents

Three Guild agents, structured JSON only, no prose:

1. **Demand Analyst** → `{segment, target_count, confidence, reason}` — must use real
   `segment_conversion_rate` values pulled from the graph, not invented numbers.
2. **Restaurant Economist** → `{discount_percent, duration_minutes, expected_orders, reason}`
   — must weigh `margin_impact`. The seed data is built so this matters: for Burger House
   on normal Fridays, 20% produces 29 orders with **negative** margin_impact while 15%
   produces 31–33 orders with **positive** margin_impact. A correct agent picks 15%.
3. **Marketplace Strategist** → `{action, discount_percent, target_segment, target_count,
   duration_minutes, expected_orders, reason}`

Guild has no Python SDK. Invoke agents via `guild agent chat` as a subprocess and parse
the JSON out. That's a real integration — the agent runs on Guild's runtime.

## Scope

~2 hours. Not building: auth, payments, real marketplace, customer accounts, restaurant
integrations, ML models, analytics dashboards, production infra. The detector is
rules-based on purpose — the intelligence lives in the graph memory and the agents.

A reliable demo beats an elegant architecture. The opportunity must trigger every time.

## Reporting

At every milestone, in plain English: what works, what doesn't, what Riddhiman must do
manually, what's left.
