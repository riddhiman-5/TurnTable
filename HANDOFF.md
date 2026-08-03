# Handoff — start here in Claude Code

Everything below was verified by fetching live docs and importing the actual packages,
not from memory. Date: 2026-08-03.

---

## Run this first

```bash
cd "marketplace-rescue"

python3 -V                      # must be 3.11+ — see gotcha #1
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env            # then fill in the two blanks
guild setup                     # installs Guild's Claude Code skills into this folder
```

Two blanks in `.env`:

- `LASER_CONNECTION_STRING` — Laser Stack printed this when you ran `./scripts/up`
- `ROCKETRIDE_APIKEY` — RocketRide dashboard → Settings → API Keys

Then, in order, stopping at the first failure:

```bash
python3 scripts/test_falkordb.py
python3 scripts/test_laserdata.py
python3 scripts/test_rocketride.py
python3 scripts/test_guild.py       # needs an agent created first — it tells you how
```

Then seed memory:

```bash
python3 backend/data/seed_falkordb.py --reset
```

---

## Four gotchas that will cost you time if you hit them cold

### 1. `rocketride` needs Python 3.11+, despite claiming 3.10

PyPI metadata says `requires_python >=3.10`. The package imports
`typing.NotRequired`, which landed in 3.11. On 3.10 it dies at import:

```
ImportError: cannot import name 'NotRequired' from 'typing'
```

Confirmed by installing rocketride 1.3.0 and importing it. If `python3 -V` shows 3.10,
fix it before anything else:

```bash
brew install python@3.12
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

### 2. The RocketRide env var is `ROCKETRIDE_APIKEY`

Not `ROCKETRIDE_API_KEY`. The client reads `ROCKETRIDE_URI` and `ROCKETRIDE_APIKEY`.
`scripts/test_rocketride.py` normalises both spellings so you aren't stuck, but set the
correct one.

### 2b. RocketRide Cloud endpoint is `api.rocketride.ai`, NOT `cloud.rocketride.ai`

The docs contradict each other. The Python SDK page says `https://cloud.rocketride.ai`;
the Cloud page (`docs.rocketride.org/cloud`) says `https://api.rocketride.ai`. The Cloud
page is right — `cloud.rocketride.ai` is the web console and answers a WebSocket upgrade
with a normal HTML page:

```
ConnectionError: server rejected WebSocket connection: HTTP 200
```

Correct value:

```
ROCKETRIDE_URI=https://api.rocketride.ai
```

The SDK appends `/task/service` itself — a successful connection reports
`wss://api.rocketride.ai/task/service`. Do not add the path manually.

**Verified working 2026-08-03:** pipeline started, token returned, payload accepted,
task status read back. The hand-written `launch_marketplace_offer.json` runs as-is —
no need to rebuild it in the visual editor.

Note that a webhook-source pipeline reports `completed: False` with
`status: "Webhook ready"`. That is correct, not a hang: the pipeline is a listener, not
a batch job. The `objectId` in the `send()` response is what confirms data went through.

### 3. Use `historical_campaigns_v2.csv`, not `historical_campaigns.csv`

There are two CSVs in the folder. The v2 file is the 25-row one with `context_tag`,
`segment_conversion_rate`, `restaurant_margin_percent`, and `margin_impact` — the
columns the Restaurant Economist actually needs. The other is an older 20-row version
without them. The seeder already points at v2.

### 4. LaserData: Python SDK, not npm

`laser-sdk` on PyPI ships a `macosx_11_0_arm64` / universal2 wheel, so Apple Silicon is
fine and the backend stays single-language. Confirmed API by introspection:

```python
laser = await ls.Laser.connect(connection_string)
topic = laser.stream("marketplace").topic("events", cls=MarketplaceEvent)
await topic.ensure(partitions=1)
await topic.publish(event).send()
records = topic.records("reader-name")
rec = await records.next()
```

---

## The demo scenario — and why it proves reasoning, not replay

```
Burger House (R001) · Friday 18:00-19:00 · context: normal
capacity 100 · expected 78 · current orders 29 · 38 minutes left
```

**No row in the CSV has `current_orders = 29`.** Checked. So the system cannot be
replaying a stored answer — it has to match on *similar* conditions and reason.

What the graph returns for that query (7 comparable campaigns, verified):

| campaign | offer | disc | segment | conv | orders | revenue | margin |
|---|---|---|---|---|---|---|---|
| C-2009 | discount | 15% | nearby_repeat_customers | 0.18 | 33 | $410 | **positive** |
| C-2001 | discount | 15% | nearby_repeat_customers | 0.17 | 31 | $387 | **positive** |
| C-2022 | discount | 15% | nearby_repeat_customers | 0.17 | 31 | $387 | **positive** |
| C-2004 | discount | 20% | nearby_repeat_customers | 0.19 | 29 | $341 | **negative** |
| C-2003 | free_delivery | 0% | nearby_repeat_customers | 0.11 | 19 | $228 | neutral |
| C-2010 | free_delivery | 0% | new_customers | 0.05 | 8 | $96 | neutral |
| C-2002 | discount | 10% | new_customers | 0.04 | 7 | $84 | positive |

**This is the whole pitch in one table.** A naive system picks 20% — highest conversion
rate at 0.19. The right answer is 15%, because 20% shows `margin_impact = negative` for
this restaurant at 22% margin. The Restaurant Economist has to catch that.

If the agents pick 20%, the prompt isn't weighting `margin_impact` hard enough. That's
the single most important thing to get right for the demo to land.

### Why 15% actually wins — verified, not asserted

The first version of this claim did not survive its own test. Comparing on *net revenue*,
20% looked better: more orders, more money. The claim only holds on the right metric.

The discount comes out of the **restaurant's** margin, not the marketplace's. What the
restaurant keeps is `gross_revenue × (margin_percent − discount_percent) / 100`:

| | orders | gross revenue | restaurant keeps |
|---|---|---|---|
| 20% discount | 34 | $416 | **$8** |
| 15% discount | 31 | $379 | **$27** |

Three fewer orders, three and a half times the money back to the restaurant. That is the
sentence to say to judges, and `scripts/test_logic.py` asserts it so it can't silently
break. If you change the outcome maths, run that test.

Segment choice is similarly grounded: `far_away_customers` converts at 0.01 across the
board. `new_customers` at 0.04–0.06. `nearby_repeat_customers` at 0.17–0.19. The Demand
Analyst should read those numbers out of the graph, not guess them.

---

## Graph schema (as built by the seeder)

```
(Restaurant {id, name, margin_percent})
    -[:HAS_CAMPAIGN]-> (Campaign {id, offer_type, discount_percent, target_count,
                                  duration_minutes, capacity, expected_orders,
                                  current_orders, unused_capacity, minutes_remaining,
                                  discount_cost, margin_impact, timestamp, source})
Campaign -[:TARGETED]->        (CustomerSegment {name})
Campaign -[:OCCURRED_DURING]-> (TimeWindow {key, day_of_week, window})
Campaign -[:UNDER_CONDITION]-> (DemandCondition {key, context_tag, utilization_band})
Campaign -[:PRODUCED]->        (Outcome {campaign_id, orders_generated,
                                         incremental_revenue, segment_conversion_rate,
                                         discount_cost, margin_impact})
```

`utilization_band` buckets `current_orders / capacity` into severe (<40%), moderate
(40–60%), mild (>60%). Seed data distribution: 14 severe, 8 moderate, 3 mild. This is
what lets the system match "similar situations" rather than exact ones.

`Campaign.source` is `'historical'` for seeded rows. Write new campaigns with
`source: 'live'` so you can tell memory apart from history when closing the loop.

---

## Build status — updated 2026-08-03, mid-hackathon

| | Status |
|---|---|
| FalkorDB | ✅ **verified live** — connect/write/query/read-back |
| FalkorDB seeded | ✅ **25 campaigns loaded**, demo query returns 7 rows |
| LaserData | ✅ **verified live** — publish and consume round trip |
| RocketRide | ✅ **verified live** — pipeline executed, real token + response |
| Logic tests | ✅ **25/25 passing** |
| Guild agents | ✅ three agents saved to workspace `marketplace-rescue` |
| Guild end-to-end (`test_guild.py`) | ⬜ **not yet run — you are here** |
| Full demo (`run_demo.sh`) | ⬜ not yet run |

### Environment facts confirmed on this machine

- Python **3.11.8** (conda base). All packages installed there.
- FalkorDB browser UI is on **port 3001**, not 3000 — port 3000 was already taken.
  Container: `docker run -d -p 6379:6379 -p 3001:3000 falkordb/falkordb:latest`.
  Several scripts print "localhost:3000" as a hardcoded string; ignore it, use 3001.
- Laser Stack local at `127.0.0.1:8090`.
- Shell is **zsh** — `!` in a glob triggers history expansion. Use
  `find <dir> -mindepth 1 -maxdepth 1 -exec mv {} . \;` rather than `.[!.]*`.

### What to do next

1. `python3 scripts/test_guild.py`
2. `./run_demo.sh`

### Guild setup gotchas (already hit and resolved — documented so they do not repeat)

- **`guild agent init` creates a nested folder.** Running it inside
  `guild-agents/demand-analyst/` produces `guild-agents/demand-analyst/demand-analyst/`.
  The contents must be flattened up one level, because `backend/config.py` expects
  `guild.json` at `guild-agents/<name>/`.
- **`guild agent init` overwrites `agent.ts`** with a blank template that imports
  GitHub tools. The three real prompts must be restored after init. They currently
  are — each file starts with a comment reading `AGENT 1/2/3 — ...`. If you see
  "This is a template for creating a new agent", the prompt was clobbered again.
- **A workspace must exist before `guild agent save --wait` will validate.**
  `guild workspace create marketplace-rescue` then `guild workspace select`.
- Agent type at the prompt is **Guild TypeScript**; category **Data & Analytics**.

### Remaining unknown

`guild agent chat` stdout format has still not been observed. `guild_service._extract_json`
pulls the largest JSON object out of the output and tolerates code fences. If parsing
fails, that function is the place to adjust — not the agent prompts.

### Known soft spots — check these first when something breaks

- **~~RocketRide pipeline JSON~~** — RESOLVED. Executed successfully as written. No need
  to rebuild it in the visual editor.
- **~~`topic.records().next()`~~** — RESOLVED. Publish and consume verified end to end.
- **Guild output parsing.** Still unobserved. `guild_service._extract_json` is the first
  place to look if `test_guild.py` fails to parse a response.
- **Agents picking 20%.** If the Restaurant Economist chooses the margin-negative option,
  the prompt needs hardening, not the data. The trade-off is already explicit in the
  system prompt, including the retained-margin formula and the $8-vs-$27 comparison.

---

## What could not be verified from Cowork

The Cowork sandbox is an isolated Linux VM. It cannot reach `localhost:6379` on your Mac
or your Laser Stack — confirmed by testing. So these scripts are written from verified
API surfaces but have **not been executed against your running services**. First run is
on you. If something breaks, the failure messages name the likely cause.

What *was* verified here: every package exists on PyPI with a macOS-compatible wheel,
every SDK method used exists (checked by importing and introspecting), all four doc
sites are live, the CSV parses cleanly with zero type-coercion errors, and the demo
query returns the 7 rows shown above.
