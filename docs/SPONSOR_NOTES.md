# Sponsor Integration Notes — VERIFIED from official docs

> Fetched and verified 2026-08-03. Every command and package name below came from
> the official documentation, not from memory. If a doc changes, the doc wins —
> re-check before coding.

---

## 1. FalkorDB — persistent graph memory

**Docs:** https://docs.falkordb.com/

**What it actually is:** A graph database built as a Redis module. OpenCypher query
language. Speaks RESP and Bolt. Not a REST-first product — you use a client library.

**Local (recommended for the hackathon):**
```bash
docker run -p 6379:6379 -p 3000:3000 -it --rm falkordb/falkordb:latest
```
- Port `6379` — database (client connections)
- Port `3000` — FalkorDB Browser web UI, useful for showing the graph to judges

**Cloud alternative:** https://app.falkordb.cloud (free tier available). Skips Docker entirely.

**Python client:**
```bash
pip install falkordb
```
```python
from falkordb import FalkorDB

db = FalkorDB(host='localhost', port=6379)
g = db.select_graph('marketplace_rescue')

g.query("""CREATE (:Restaurant {id:'R001', name:'Burger House'})""")

res = g.query("""MATCH (r:Restaurant) WHERE r.name = $name RETURN r.id""",
              params={'name': 'Burger House'})
for row in res.result_set:
    print(row[0])
```

**Demo asset:** the Browser UI at http://localhost:3000 renders the graph visually.
Worth showing on screen during the judge demo — it makes "memory" tangible.

---

## 2. RocketRide — AI workflow / action layer

**Docs:** https://docs.rocketride.org/

**What it actually is:** An open-source runtime for AI pipelines. Pipelines are
**portable JSON**, executed by a C++ core. Runs on your laptop, self-hosted, or
RocketRide Cloud. It is NOT "an API endpoint you call" — you author a pipeline and
then execute it via SDK, WebSocket, or MCP.

**Paths available:**
| Path | Command | Notes |
|---|---|---|
| Python SDK | `pip install rocketride` | Best fit for our FastAPI backend |
| TypeScript SDK | `npm install rocketride` | Not needed here |
| VS Code extension | visual pipeline canvas | Easiest way to *author* the pipeline JSON |
| MCP | expose pipeline as an MCP tool | Alternative integration route |
| Self-hosting | Docker / local runtime | https://docs.rocketride.org/self-hosting |

**Key reference pages to read before coding:**
- Pipeline JSON reference: https://docs.rocketride.org/pipeline-reference
- CLI reference: https://docs.rocketride.org/cli
- Python SDK: https://docs.rocketride.org/develop/python
- Nodes catalogue (50+): https://docs.rocketride.org/nodes
- Anthropic integration: https://docs.rocketride.org/integrations/anthropic

**Our pipeline:** `launch_marketplace_offer` — takes the agent decision as input,
executes the (simulated) marketplace action, returns a campaign ID and status.

**Open question to resolve during validation:** whether to run the local runtime
(needs Docker or the VS Code extension's bundled server) or RocketRide Cloud.
Decide after checking what starts fastest on the Mac.

---

## 3. Guild — multi-agent collaboration layer

**Docs:** https://docs.guild.ai/ · CLI: https://docs.guild.ai/cli/getting-started

**What it actually is:** A control plane for AI agents. Agents are **TypeScript**
programs deployed to the Guild backend and run by Guild's runtime. You develop them
locally with the CLI, then `save`/`publish`.

**Prerequisites:** Node.js 18+, and a Guild account (access comes from your Guild contact).

**Install and authenticate — no API key in chat or files:**
```bash
npm i @guildai/cli -g
guild auth login      # opens browser to app.guild.ai
guild auth status
guild doctor          # full setup diagnostic
```

**Claude Code skills — do this, it matters:**
```bash
guild setup
```
Installs Guild SDK reference + CLI workflow docs into `.claude/skills/` so the coding
assistant works from current Guild patterns instead of guessing.

**Create an agent:**
```bash
mkdir demand-analyst && cd demand-analyst
guild agent init --name demand-analyst --template LLM
```

Templates: `LLM` (prompt + tools, start here), `AUTO_MANAGED_STATE` (procedural TS),
`BLANK`.

**Project structure per agent:**
```
agent.ts        # your code — this is the only file you edit
package.json    # do NOT add @guildai/agents-sdk, zod, or @guildai-services/* here
tsconfig.json
guild.json      # CLI-managed, do not edit
```

**Development loop:**
```bash
guild agent test                      # interactive session
guild agent chat "message"            # single message — this is our backend hook
guild agent save --message "..."      # commit + version
guild agent save --message "..." --wait --publish
```

**Hard rules from the docs:**
- Agent code lives at `agent.ts` in the project root
- Call tools only through `task.tools.<name>(args)`
- Use `guild agent save` / `guild agent pull`, never raw git
- Never edit `guild.json`

**⚠️ INTEGRATION RISK — resolve early:** the documented developer surface is the
TypeScript SDK and the CLI. Our backend is Python/FastAPI. Options:
1. Shell out from Python to `guild agent chat "<json>"` and parse structured output
2. Check `https://docs.guild.ai/llms.txt` for a REST/API surface we can call directly
3. Move the agent-orchestration step into a small Node process

**Decide this before writing `guild_service.py`.** Option 1 is the fastest path and is
a legitimate, non-faked integration.

---

## 4. LaserData — live / streaming data layer

**Docs:** https://docs.laserdata.com/

**What it actually is:** LaserData Cloud, an enterprise platform on top of **Apache
Iggy** (Rust message streaming). Two distinct surfaces — don't confuse them:

| Surface | Tool | Purpose |
|---|---|---|
| **Control plane** | `laser` CLI | provision/manage deployments, networking, keys |
| **Data plane** | `laser-sdk` | publish/consume messages from application code |

**Sign up:** https://laserdata.cloud — Free tier deployment on AWS or GCP, no credit
card. Free-tier Managed deployments get a default `0.0.0.0/0` access rule, so no
network config needed.

**CLI install (macOS arm64 supported):**
```bash
curl -fsSL https://cli.laserdata.cloud/install.sh | sh
```

**Install WITH the Claude Code skill pack — recommended:**
```bash
curl -fsSL https://cli.laserdata.cloud/install.sh | sh -s -- --with-cc-skills
```
Skill pack docs: https://docs.laserdata.com/cli/claude-skills

**Authenticate — the API key is prompted for, masked, and stored in macOS Keychain:**
```bash
laser auth login --tenant-id <numeric-id>
laser version
laser tenant get
laser tenant structure -o json
```
Only the account name lands on disk; the secret stays in the keyring. The tenant ID
resolves from `--tenant-id`, then `LD_TENANT_ID`, then the saved context.

**Provision a deployment:**
```bash
laser deployment create-starter --cloud aws --region us-east-1
laser deployment watch --deployment-id <id>
laser tui        # full-screen dashboard, nice for the demo
```

**Python SDK (data plane — this is what the backend uses):**
```bash
pip install laser-sdk
```
```python
import asyncio
from dataclasses import dataclass
import laser_sdk as ls

@dataclass
class Order:
    id: int
    total: int

async def main():
    async with await ls.Laser.connect(CONNECTION_STRING) as laser:
        topic = laser.stream("shop").topic("orders", cls=Order)
        await topic.ensure(partitions=2)

        await topic.publish(Order(id=1, total=99)).send()

        records = topic.records("log-reader")
        while (record := await records.next()) is not None:
            print(record.value.total)

asyncio.run(main())
```

**Local fallback (no Cloud account needed):** run Apache Iggy locally via the
`docker-compose.yml` in https://github.com/laserdata/laser-sdk — starts on
`127.0.0.1:8090`, no credentials. Same SDK code, only the connection string changes.
Good insurance if Cloud provisioning is slow on hackathon day.

**The eight primitives** (`Log`, `Views`, `Changes`, `State`, `Graph`, `Memory`,
`Context`, `Fabric`) all hang off one connection. We only need **Log** — publish and
consume marketplace events. Don't get pulled into the rest.

> Note: LaserData also offers `Graph` and `Memory` primitives. Resist using them —
> FalkorDB is the mandated memory layer for this project, and overlapping the two
> muddles the story for judges.

---

## Environment findings (Cowork sandbox — NOT your Mac)

Checked in the Linux sandbox where Cowork runs code:

| Tool | Status |
|---|---|
| Python | 3.10.12 ✅ |
| Node | v22.22.3 ✅ |
| npm | 10.9.8 ✅ |
| git | 2.34.1 ✅ |
| Docker | ❌ not available |
| guild / laser / rocketride CLIs | ❌ not installed |

**This is why the build must happen in Claude Code on your Mac**, not in Cowork:
`guild auth login` needs a browser, `laser auth login` needs the macOS Keychain, and
FalkorDB local needs Docker. Run `scripts/check_env.sh` on the Mac for the real numbers.
