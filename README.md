# Marketplace Rescue

**Detects real-time supply–demand imbalance, remembers what interventions worked
before, coordinates AI agents to pick the best one, and executes it before
marketplace value expires.**

Built for the Memory Meets Motion hackathon.

---

## The problem

A restaurant on a food-delivery marketplace can handle 100 orders this hour. It has
29, with 34 minutes left. Seventy-one order slots are about to expire worth nothing —
to the restaurant, to the marketplace, and to the customer who would have ordered.

Detecting that was never the hard part. Any dashboard can show a number falling.

The hard part is knowing **what action will actually work** — not "a discount," but
*which* discount, to *which* customers, under *which* margin constraint — and acting
inside the window that still matters.

## What makes it more than a recommendation engine

The system has run 25 campaigns across three restaurants. It remembers not just that
discounts work, but what each one cost.

For Burger House on a normal Friday evening, the graph returns:

| Offer | Campaigns | Conversion | Avg orders | Margin history | Verdict |
|---|---|---|---|---|---|
| 20% discount | 1 | **19.0%** | 29 | 1 of 1 negative | REJECTED — margin |
| 15% discount | 3 | 17.3% | 32 | all positive | **CHOSEN** |
| 10% discount | 1 | 4.0% | 7 | all positive | REJECTED — weak |
| Free delivery | 2 | 8.0% | 14 | neutral | viable |

A conversion-optimising system picks 20%. It converts best.

Ours picks 15%, because the discount comes out of the **restaurant's** margin, and
this restaurant runs at 22%:

| | Orders | Gross revenue | Restaurant keeps |
|---|---|---|---|
| 20% discount | 34 | $416 | **$8** |
| 15% discount | 31 | $379 | **$27** |

Three fewer orders. Three and a half times the money back to the restaurant.

That distinction only exists because the system remembers what 20% cost here before.
It is asserted nowhere and computed everywhere — `scripts/test_logic.py` fails the
build if it stops being true.

---

## Architecture

```
                    ┌──────────────────────────────┐
                    │   Single-page frontend       │
                    │   two roles, one engine      │
                    └──────────────┬───────────────┘
                                   │  JSON over HTTP
                                   │  (no credential ever reaches the browser)
                    ┌──────────────▼───────────────┐
                    │   FastAPI backend            │
                    │   backend/main.py            │
                    └──┬────────┬────────┬─────────┘
                       │        │        │        │
        ┌──────────────▼┐ ┌─────▼───┐ ┌──▼─────┐ ┌▼──────────────┐
        │  LaserData    │ │FalkorDB │ │ Guild  │ │  RocketRide   │
        │  live signal  │ │ memory  │ │ agents │ │    action     │
        └───────────────┘ └────┬────┘ └────────┘ └───────────────┘
                               ▲                         │
                               └─── outcome written back ┘
```

The loop, and why it is a loop:

```
LIVE EVENT → MEMORY → MULTI-AGENT DECISION → ACTION → OUTCOME → MEMORY UPDATE
 LaserData   FalkorDB        Guild            RocketRide          FalkorDB
```

The last arrow is the point. Every executed campaign is written back to the graph with
`source: 'live'`, so the next similar Friday retrieves it as evidence alongside the
seeded history. Memory produces motion; motion produces new memory.

---

## The four sponsor technologies

Each does work no other one can. Remove any and the loop breaks at a named place.

### LaserData — the live signal

`backend/services/laserdata_service.py`

Runs on local Laser Stack (Apache Iggy). The backend opens a typed consumer at startup
and holds the latest observed state per restaurant. `backend/data/simulator.py`
publishes `CAPACITY_UPDATE` and `ORDER_CREATED` events onto the same topic.

```python
async with await ls.Laser.connect(conn) as laser:
    topic = laser.stream("marketplace").topic("events-v2", cls=MarketplaceEvent)
    await topic.ensure(partitions=1)
    records = topic.records(reader_name)
    while True:
        rec = await records.next()
        _latest[rec.value.restaurant_id] = rec.value
```

Nothing is read from a file. **Remove it and nothing ever triggers** —
`GET /api/opportunities/{id}` returns 503 with "No live signal," which is exactly what
it does today if you stop the producer.

*Engineering note:* a Laser topic is typed by the dataclass bound with `cls=`. Two
schemas on one topic causes `TypedDecodeError` on read. The verification probe uses its
own topic for this reason.

### FalkorDB — persistent graph memory

`backend/services/falkordb_service.py` · `backend/data/seed_falkordb.py`

Local Docker, OpenCypher. Six node types, five relationship types:

```
(Restaurant {margin_percent}) -[:HAS_CAMPAIGN]-> (Campaign)
Campaign -[:TARGETED]->        (CustomerSegment)
Campaign -[:OCCURRED_DURING]-> (TimeWindow)
Campaign -[:UNDER_CONDITION]-> (DemandCondition {context_tag, utilization_band})
Campaign -[:PRODUCED]->        (Outcome {conversion_rate, margin_impact})
```

Retrieval matches on restaurant + day + demand condition — deliberately **not** an
exact match on order count, because the whole point is generalising from similar
situations to a new one.

`DemandCondition` buckets utilization into severe / moderate / mild so "similar" is a
real join rather than a similarity score.

**Remove it and the system cannot learn** — it would be a rules engine picking the
deepest discount, which the data shows is the wrong answer.

### Guild — multi-agent decision

`backend/services/guild_service.py` · `guild-agents/*/agent.ts`

Three TypeScript agents published to a Guild workspace, invoked in sequence, each
seeing the previous output. Structured JSON only.

| Agent | Question | Output |
|---|---|---|
| Demand Analyst | Who should receive this? | `{segment, target_count, confidence, reason}` |
| Restaurant Economist | What offer makes economic sense? | `{discount_percent, duration_minutes, expected_orders, reason}` |
| Marketplace Strategist | What do we actually do? | `{action, discount_percent, target_segment, target_count, duration_minutes, expected_orders, reason}` |

Guild has no Python SDK, so the backend shells out to the documented CLI. The agent
genuinely executes on Guild's runtime:

```python
proc = await asyncio.create_subprocess_exec(
    "guild", "workspace", "chat",
    "--agent", agent_name, "--workspace", workspace,
    "--once", "--no-splash", message, ...)
```

**Remove it and three competing objectives never get reconciled.** Fill rate, restaurant
margin, and marketplace revenue pull in different directions; the Economist exists
specifically to stop the Analyst's conversion-maximising instinct.

### RocketRide — action execution

`backend/services/rocketride_service.py` · `rocketride/launch_marketplace_offer.json`

RocketRide Cloud. The offer is a portable pipeline JSON executed on their engine —
started with `use()`, fed with `send()`, status read back, then terminated.

```python
started = await client.use(filepath=str(PIPELINE))
token   = started["token"]
result  = await client.send(token, payload, mimetype="application/json")
status  = await client.get_task_status(token)
```

Returns a real campaign token. **Remove it and the system observes but never acts** —
which is every analytics product that already exists.

---

## Two roles, one engine

The same live data and the same agent reasoning, rendered for two very different people.

**Restaurant owner** — no graph, no agent trace, no segment jargon. What is happening,
what it is worth, one decision:

> Tonight is running quiet. You have room for about 67 more orders and 34 minutes left.
> We can put 15% off in front of your regulars nearby for the next 45 minutes. Expect
> roughly 31 extra orders, about $379 of business you would not have had. The
> marketplace team handles the rest — you just say go.

**Marketplace ops** — the memory table, every offer level considered with its verdict,
the draft customer message, all three agents' reasoning, the coordination timeline, and
both sides' economics.

Nothing reaches a customer without the owner releasing it and ops sending it. The
authorization layer is visible, not implied.

---

## Verification — no faked integrations

Each sponsor has a standalone test that performs a real round trip and fails loudly.

```bash
python3 scripts/test_logic.py       # 25 assertions, no services needed
python3 scripts/test_falkordb.py    # connect → write → query → read back → clean up
python3 scripts/test_laserdata.py   # publish an event → consume it back
python3 scripts/test_rocketride.py  # execute the pipeline → real token + response
python3 scripts/test_guild.py       # invoke an agent → parse structured JSON
```

`run_demo.sh` runs all four and **refuses to start** if any fails. There is no mock
path, no fallback, no hardcoded decision. When a sponsor service is down the UI shows a
real error naming the cause.

`test_logic.py` is the one worth reading. It asserts the detector fires on the demo
scenario and stays quiet otherwise, that outcome maths are deterministic, that the demo
scenario appears nowhere in the seed data, and that 15% returns more to the restaurant
than 20%. That last assertion caught the claim being false on net revenue — the metric
was wrong, not the conclusion, and the fix is in the commit history.

---

## Setup

Requires **Python 3.11+**. `rocketride` declares 3.10 but imports `typing.NotRequired`,
which is 3.11.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

docker run -d -p 6379:6379 -p 3001:3000 falkordb/falkordb:latest
# Laser Stack: git clone https://github.com/laserdata/laser-stack && ./scripts/up

cp .env.example .env      # fill LASER_CONNECTION_STRING and ROCKETRIDE_APIKEY

npm i @guildai/cli -g
guild auth login
guild workspace create marketplace-rescue
guild workspace select
```

For each agent in `guild-agents/`:

```bash
guild agent init --name <name> --template LLM   # keep the existing agent.ts
guild agent save --message "initial" --wait --publish
guild workspace agent add <owner>~<name>        # published is not the same as installed
```

Then:

```bash
python3 backend/data/seed_falkordb.py --reset
./run_demo.sh
```

App on `http://127.0.0.1:8000`. Graph browser on `http://localhost:3001`.

Credentials live in `.env` (gitignored), the macOS Keychain, or `~/.guild/config.json`.
None reach the browser.

---

## Data

`historical_campaigns_v2.csv` — 25 campaigns, 3 restaurants, with context tags
(rain / heatwave / local event / normal), per-segment conversion rates, restaurant
margin, and margin impact. Synthetic, loaded as-is.

**Historical data is seeded into FalkorDB. Live data arrives through LaserData.** The
demo scenario — 29 orders, 38 minutes — appears nowhere in the seed file. Asserted in
`test_logic.py`. The system generalises from similar Fridays; it does not replay a
stored answer.

---

## Scope

Built in roughly two hours. Deliberately not built: authentication, payments, a real
delivery marketplace, customer accounts, restaurant integrations, ML models,
production infrastructure.

The opportunity detector is rules-based on purpose. The intelligence belongs in the
graph memory and the agent reasoning, and a transparent detector means the demo
triggers every time.

## Where it goes next

The graph is shared across restaurants. Taco Loft and Sushi Nook are already in it with
different margins and the same pattern. Every campaign any restaurant runs improves the
next recommendation for all of them — which is what makes this expand into a new city
rather than start from zero.

The honest weakness: conversion rates drift and every historical campaign currently
counts equally regardless of age. Recency weighting on the memory query is the first
thing production would need.

---

## Docs

- `ARCHITECTURE.md` — request lifecycle, file map, graph model, every integration detail
- `docs/DEMO_SCRIPT.md` — 2-minute judge walkthrough with anticipated questions
- `docs/SPONSOR_NOTES.md` — verified API facts for all four sponsors
- `HANDOFF.md` — build status and every integration gotcha hit along the way
- `rocketride/README.md` — pipeline design and schema source
