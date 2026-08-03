# Architecture

How Marketplace Rescue is put together, why it is put together that way, and what
happens on every request.

---

## The shape of the system

```
                       ┌─────────────────────────────────┐
   browser ──HTTP──▶   │  frontend/index.html            │
                       │  single page · two role views   │
                       └───────────────┬─────────────────┘
                                       │ fetch(/api/...)
                       ┌───────────────▼─────────────────┐
                       │  backend/main.py   FastAPI      │
                       │  the only thing holding secrets │
                       └──┬────────┬────────┬─────────┬──┘
                          │        │        │         │
        ┌─────────────────▼┐  ┌────▼─────┐ ┌▼───────┐ ┌▼──────────────┐
        │ laserdata_service│  │ falkordb │ │ guild  │ │  rocketride   │
        │  async consumer  │  │ _service │ │_service│ │   _service    │
        └─────────┬────────┘  └────┬─────┘ └───┬────┘ └───────┬───────┘
                  │ laser-sdk       │ falkordb │ subprocess    │ rocketride
                  │ (Iggy/TCP)      │ (RESP)   │ (guild CLI)   │ (WebSocket)
        ┌─────────▼────────┐  ┌─────▼────┐ ┌───▼────┐ ┌────────▼──────┐
        │  Laser Stack     │  │ FalkorDB │ │ Guild  │ │  RocketRide   │
        │  localhost:8090  │  │ :6379    │ │ cloud  │ │    cloud      │
        └──────────────────┘  └──────────┘ └────────┘ └───────────────┘
```

Four different transports — TCP streaming, Redis protocol, a subprocess, and a
WebSocket. That is not incidental complexity; it is what integrating four
independent platforms actually looks like, and each service module exists to keep
that mess out of `main.py`.

---

## File map

```
backend/
  main.py                     FastAPI app, endpoints, lifespan, error translation
  config.py                   all env reading in one place, secrets never logged
  models.py                   pydantic + dataclass shapes shared across modules
  services/
    laserdata_service.py      live event consumer + producer helpers
    falkordb_service.py       recall() and remember() — the memory API
    guild_service.py          three-agent sequence over the Guild CLI
    rocketride_service.py     pipeline execution + response text extraction
  opportunity/
    detector.py               rules-based opportunity detection
    outcome.py                deterministic outcome simulation + margin maths
  data/
    seed_falkordb.py          CSV → graph
    simulator.py              live event producer

frontend/index.html           entire UI: markup, styles, logic. No build step.
guild-agents/*/agent.ts       three agent system prompts (TypeScript, Guild SDK)
rocketride/*.pipe|.json       two pipelines: plain execute, and LLM copywriter
scripts/test_*.py             one verification per sponsor + offline logic suite
```

`frontend/index.html` is deliberately one file. A hackathon frontend that needs
`npm install` before it renders is a frontend that fails during judging.

---

## Request lifecycle

### Startup

`main.py` `lifespan()` starts a background task:

```python
laser.start_consumer()   # → _supervised() → consume_forever()
```

`consume_forever` opens a Laser connection, ensures the topic, and loops on
`records.next()`, writing each decoded event into a module-level dict keyed by
restaurant. The reader name is randomised per process:

```python
reader_name = f"mr-backend-{uuid.uuid4().hex[:8]}"
```

A reused reader name resumes from its stored offset, so a restarted backend
silently skips every event published while it was down. That failure looks
exactly like "no live signal" and cost an hour to find.

The task is wrapped in `_supervised()` so a crash logs loudly instead of the task
vanishing and the UI just going quiet.

### `GET /api/opportunities/{restaurant_id}`

Polled every 1.5s by the page.

1. Read the latest event from `laser._latest`. None → **503**, not fake data.
2. Look up the restaurant name in FalkorDB.
3. `detector.detect(event, name)`.

The detector requires four conditions simultaneously — unused capacity above a
threshold, demand meaningfully below expectation, a window short enough to matter,
and enough time left to act. Each produces a human-readable string in `reasons`
or `blocked_by`, so the UI can explain itself without a second endpoint.

It is rules-based on purpose. Twenty-five campaigns is not a training set, and a
transparent detector triggers identically every run — which matters more in a
demo than sophistication.

### `POST /api/analyze`

The expensive one. **Live signal → memory → agents.**

```
detect() ──▶ memory.recall() ──▶ agents.decide() ──▶ cached in _last_analysis
```

`recall()` runs a Cypher query matching restaurant + day of week + context tag.
Deliberately *not* an exact match on order count — generalising from similar
situations to a new one is the entire premise.

It returns three things:

- `campaigns` — comparable past campaigns, ordered by orders generated
- `segment_performance` — real average conversion per segment, aggregated in Cypher
- `best` — highest-volume campaign **among those that did not hurt margin**

That last filter is the product in one line:

```python
margin_safe = [c for c in campaigns if c.margin_impact in ("positive", "neutral")]
best = margin_safe[0] if margin_safe else (campaigns[0] if campaigns else None)
```

`agents.decide()` then runs three agents in sequence, each seeing the previous
output. If fewer than two comparable campaigns exist, the endpoint returns **409**
rather than asking agents to reason from nothing.

### `POST /api/rescue`

**Action → outcome → memory update.**

1. Optional `target_count` override — the operator's radius choice wins over the
   agent's proposal.
2. `rocketride.launch_offer()` — real pipeline execution, returns a campaign token.
3. `outcome.simulate()` — deterministic maths from the restaurant's own history.
4. `memory.remember()` — writes Campaign + Outcome back with `source: 'live'`.

If step 4 fails the endpoint returns **503 even though the offer executed**, and
says so. A campaign that ran but was not recorded is a broken loop, and the UI
should not claim success.

---

## The graph

```
(Restaurant {id, name, margin_percent})
     │
     └─[:HAS_CAMPAIGN]─▶ (Campaign {discount_percent, offer_type, target_count,
                                    duration_minutes, capacity, current_orders,
                                    unused_capacity, minutes_remaining,
                                    margin_impact, source})
                              │
              ┌───────────────┼────────────────┬──────────────────┐
      [:TARGETED]    [:OCCURRED_DURING]  [:UNDER_CONDITION]  [:PRODUCED]
              │               │                │                  │
              ▼               ▼                ▼                  ▼
    (CustomerSegment)   (TimeWindow)   (DemandCondition)      (Outcome
      {name}            {day_of_week,   {context_tag,          {orders_generated,
                         window}         utilization_band}      incremental_revenue,
                                                                segment_conversion_rate,
                                                                margin_impact})
```

Two modelling decisions worth defending:

**`DemandCondition` is shared, not per-campaign.** Utilization is bucketed into
severe (<40%), moderate (40–60%), mild (>60%) and combined with the context tag.
That turns "find similar situations" into a graph join rather than a similarity
score over raw numbers.

**`margin_impact` sits on both Campaign and Outcome.** Denormalised on purpose so
the Economist's filter is a single hop instead of a traversal on every query.

`source` is `'historical'` for seeded rows and `'live'` for anything the system
did itself — which is how you prove the loop closed.

---

## Sponsor integration detail

### LaserData

Typed publish/consume via `laser-sdk`. A topic is typed by the dataclass bound
with `cls=`:

```python
topic = laser.stream("marketplace").topic("events-v2", cls=MarketplaceEvent)
await topic.ensure(partitions=1)
await topic.publish(event).send()
```

**Two schemas on one topic causes `TypedDecodeError` on read.** The verification
probe uses a 4-field record and the app a 10-field one; they share a stream but
never a topic. If `MarketplaceEvent` gains a field, bump the topic name rather
than trying to decode old records with a new shape.

### FalkorDB

`FalkorDB.from_url("redis://localhost:6379")`, OpenCypher, all queries
parameterised. `MemoryUnavailable` is raised on connection failure and translated
to a 503 with the underlying error text — never swallowed.

### Guild

No Python SDK exists. Agents are TypeScript on Guild's runtime, so the backend
shells out to the documented CLI:

```python
"guild", "workspace", "chat",
"--agent", agent_name, "--workspace", workspace,
"--once", "--no-splash", message
```

Four things had to be true simultaneously, and each failed differently:

1. The prompt is **positional**. Piping stdin makes the CLI demand a `--mode`
   flag it does not actually accept.
2. `--once` is what makes it non-interactive. Without it the process hangs.
3. The agent must be **published** — `guild agent save --wait --publish`.
4. The agent must also be **installed in the workspace** —
   `guild workspace agent add owner~name`. Published is not the same as installed;
   this is what "Agent not found in workspace" means.

Agent output needs repair before parsing. The CLI markdown-renders replies, so
paired underscores are read as italics and dropped: `nearby_repeat_customers`
arrives as `nearbyrepeatcustomers`. `_normalize()` matches on the underscore-free
form and restores canonical spelling. The agent reasoned correctly; only the
display layer mangled it.

### RocketRide

Pipeline JSON executed on RocketRide Cloud over WebSocket:

```python
started = await client.use(filepath=str(PIPELINE))
result  = await client.send(started["token"], payload, mimetype="application/json")
status  = await client.get_task_status(started["token"])
```

Two pipelines ship. The default acknowledges execution. `launch_marketplace_offer_llm`
adds `question → llm_anthropic → response`, generating the customer push copy
inside the pipeline. `_extract_text()` probes the likely response keys and returns
empty if none match — an empty string means the UI keeps its local draft rather
than inventing one.

**Endpoint gotcha:** Cloud is `https://api.rocketride.ai`. The Python SDK docs say
`cloud.rocketride.ai`, which is the web console — pointing a client there fails the
WebSocket upgrade with `HTTP 200`. The SDK appends `/task/service` itself.

---

## Outcome maths

`opportunity/outcome.py`, deterministic so the demo is repeatable.

```
conversion    = historical rate for (segment, discount), with fallbacks
orders        = round(target_count × conversion), capped at unused_capacity
revenue       = orders × average order value from this restaurant's history
discount_cost = revenue × discount_percent / 100
restaurant_profit = revenue × (margin_percent − discount_percent) / 100
```

The discount-cost formula was reverse-engineered from the seed data and matches
it exactly: campaign C-2001 has revenue 387 at 15% and discount_cost 58.

`restaurant_profit` is the number that decides whether the intervention was worth
doing, and it is the second version of this calculation. The first compared on net
revenue, where 20% wins — more orders, more money. That was the wrong metric: the
discount comes out of the *restaurant's* margin, not the marketplace's.

| | Orders | Gross | Restaurant keeps |
|---|---|---|---|
| 20% | 34 | $416 | **$8** |
| 15% | 31 | $379 | **$27** |

`scripts/test_logic.py` asserts this. The claim was false when first written and
the test caught it; it now cannot silently regress.

---

## Failure behaviour

No mock path exists anywhere in the demo flow.

| Failure | Response |
|---|---|
| No live events | 503 "No live signal from LaserData yet" |
| FalkorDB unreachable | 503 with the connection error |
| Fewer than 2 comparable campaigns | 409 naming the seeding command |
| Guild CLI missing / agent unparseable | 503 with the raw agent output |
| RocketRide auth or pipeline failure | 503 with the exception |
| Memory write-back fails | 503 **even though the offer executed**, and says so |

`run_demo.sh` runs all four verifications first and refuses to start if any fails.
Mocks exist only in unit tests.

---

## Security

Credentials live in `.env` (gitignored), the macOS Keychain (`laser`), or
`~/.guild/config.json` (`guild`). All reading happens in `config.py`. The browser
receives only derived data. `config.redacted()` exists for logging and is never
applied to a raw value.

---

## Known limitations

**Recency.** Every historical campaign counts equally regardless of age. Conversion
rates drift; production needs time-decay weighting on the recall query.

**Single restaurant in the live path.** The graph and stream both support many; the
demo scopes to one because two minutes is two minutes.

**Agent reach sizing.** The Demand Analyst divides unused capacity by conversion
rate and can propose a reach well above anything in the restaurant's history. The
prompt tells it to sanity-check against past campaign sizes and it does so
inconsistently. The radius control exists partly because a human should own that
number anyway.

**Outcome is simulated.** RocketRide genuinely executes; no real customer is
messaged. Stated plainly in the UI and to judges.
