# RocketRide pipeline

`launch_marketplace_offer.json` is the action layer — the step that takes the agents'
decision and executes it.

## What it does

```
offer_in (webhook)  ──text──▶  dispatch_ack (response)
```

The backend calls `client.use(filepath=...)` to start the pipeline on RocketRide Cloud,
`client.send(token, offer_json)` to push the offer through it, and reads the server's
response back. That is a real execution on RocketRide's engine — the campaign record
round-trips through their runtime, not through a local function.

The customer-facing side (actually notifying 180 people) is simulated. There is no real
delivery marketplace behind this. That distinction is stated in the README and should be
stated to judges too — the integration is real, the marketplace is not.

## Schema source

Shape verified against https://docs.rocketride.org/pipeline-reference (fetched
2026-08-03). `PipelineConfig` requires `components`; each `PipelineComponent` requires
`id`, `provider`, and `config`. `webhook` and `response` are both documented providers,
and the `laneName: "text"` wiring is taken from the reference's own example.

## ⚠️ Verify before the demo

This file was written from the schema documentation, not authored in the visual editor
and not executed. Two things to confirm on your machine:

1. **Provider config fields.** `webhook` and `response` may accept or require config
   keys beyond `laneName`. Check `/nodes/webhook/webhook` and `/nodes/response`, or open
   the pipeline in the RocketRide VS Code extension, which validates as you edit.
2. **Round trip.** Run `python3 scripts/test_rocketride.py`. It now finds this file and
   will execute it end to end.

If the pipeline is rejected, the fastest fix is to build it on the visual canvas in the
extension and save over this file — the extension emits the same JSON.

## Making it do more (only if time allows)

RocketRide ships 109 nodes. An `llm_anthropic` node between input and response could
generate the customer-facing offer copy, which would make the execution step visibly
substantive in the demo. That needs an Anthropic key configured in the node, so it is a
stretch goal, not a requirement. The loop works without it.
