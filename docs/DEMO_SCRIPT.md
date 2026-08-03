# Judge demo script — 2 minutes

## Before you present

Running already: FalkorDB (Docker) and Laser Stack.

```bash
./run_demo.sh --check     # verifies all four sponsors, ~30s
./run_demo.sh             # seeds memory, starts backend, publishes live events
```

Two browser tabs:
1. `http://127.0.0.1:8000` — the app
2. `http://localhost:3000` — the FalkorDB graph browser

Tab 2 is your strongest visual. When you say "the system remembers," you click across and
there is an actual graph on screen. Don't skip it.

**Rehearse the full run at least once.** And record it — if a service drops mid-demo you
switch to the video and keep talking instead of debugging in front of judges.

---

## The script

### Open — the problem (20s)

> "Food marketplaces lose value constantly to temporary supply–demand imbalance. Right
> now, Burger House can handle 100 orders this hour. It has 29, with 38 minutes left.
> Seventy-one slots are about to expire worthless.
>
> Detecting that was never the hard part. Any dashboard can. The hard part is knowing
> what action will actually work — and acting before the window closes."

Point at the live panel. The numbers are updating off LaserData.

### Memory (30s)

Click **Analyze opportunity**. While it runs, switch to the graph tab.

> "This is our memory layer in FalkorDB. Every past campaign, what conditions it ran
> under, who it targeted, and what it produced. We're asking it: what worked for this
> restaurant, on Friday evenings, under normal conditions?"

Switch back. Seven comparable campaigns are on screen.

> "Seven similar situations. Note that today's exact situation — 29 orders, 38 minutes —
> has never happened before. The system isn't replaying a stored answer. It's
> generalising from similar ones."

### The decision — this is the moment (35s)

> "Look at what a naive system would do. The 20% discount converts best: 0.19, 34 orders.
> Highest volume on the board. Most systems would pick it.
>
> Ours picks 15%. Because the discount comes out of the restaurant's margin, and this
> restaurant runs at 22%. At 20%, they keep two points — eight dollars. At 15%, they keep
> seven points — twenty-seven dollars. Three fewer orders, three and a half times the
> money back to the restaurant.
>
> That distinction is the product. It only exists because the system remembers that 20%
> campaigns went margin-negative here before."

Read the Restaurant Economist's one-line reason off the screen.

### Action (20s)

Click **Activate rescue**.

> "Guild's three agents have agreed. RocketRide now executes it as a real workflow —
> that's a live pipeline run on their engine, returning a campaign ID."

Results appear.

### The loop closes (25s)

> "Thirty-one orders. Three hundred and seventy-nine dollars incremental. Forty-four
> percent of the wasted capacity recovered.
>
> And this —" (switch to the graph tab, point at the new node) "— is the part that
> matters. That outcome just got written back into memory as a live campaign. Next Friday,
> when this happens again, this result is evidence.
>
> Live signal, memory, decision, action, and the result becomes new memory. That's the
> loop."

### If asked "what's real vs simulated?"

Answer straight — it lands better than hedging:

> "The four integrations are real. LaserData genuinely carries the events. FalkorDB
> genuinely stores and serves the graph. Guild agents genuinely run on Guild's runtime.
> RocketRide genuinely executes the pipeline. What's simulated is the marketplace itself
> — there are no real customers being messaged, and the historical campaigns are
> synthetic. The plumbing is real; the restaurant isn't."

---

## Anticipated questions

**"Why not just use ML?"** Twenty-five campaigns isn't a training set. Graph retrieval
over comparable situations plus agent reasoning gets you an explainable answer today, and
every campaign you run makes the memory better. The detector is deliberately rules-based
— transparency where it's cheap, intelligence where it counts.

**"Why four separate technologies?"** Each does one thing the others can't. Take away
LaserData and nothing triggers. Take away FalkorDB and it can't learn. Take away Guild
and there's no reconciliation between conflicting objectives. Take away RocketRide and it
observes but never acts.

**"Does it scale past one restaurant?"** The graph is keyed by restaurant and the stream
is partitioned. The demo scopes to one because two minutes is two minutes.

**"What breaks first in production?"** Segment conversion rates drift. The system would
need recency-weighting on the memory query — right now every historical campaign counts
equally regardless of age.
