#!/usr/bin/env python3
"""
VERIFICATION 4/4 — Guild

Proves a real Guild agent runs and returns parseable structured JSON.

Run:  python3 scripts/test_guild.py [agent-dir]
      default agent-dir: guild-agents/demand-analyst

Guild agents are TypeScript, deployed to and executed by Guild's runtime. There
is no Python SDK — the documented surfaces are the `guild` CLI and the TS SDK.
So the Python backend invokes agents through the CLI. That is a real integration
(the agent genuinely runs on Guild), not a mock.

Prerequisites (run these first, on your Mac):
  guild auth login      # already done
  guild setup           # installs Claude Code skills into this project
  cd guild-agents/demand-analyst && guild agent save --message "initial" --wait
"""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AGENT_DIR = ROOT / (sys.argv[1] if len(sys.argv) > 1 else "guild-agents/demand-analyst")

LIVE_STATE = {
    "restaurant_id": "R001",
    "restaurant_name": "Burger House",
    "day_of_week": "Friday",
    "time_window": "18:00-19:00",
    "context_tag": "normal",
    "capacity": 100,
    "expected_orders": 78,
    "current_orders": 29,
    "unused_capacity": 71,
    "minutes_remaining": 38,
    "historical_matches": [
        {"segment": "nearby_repeat_customers", "conversion_rate": 0.17, "orders_generated": 31},
        {"segment": "new_customers", "conversion_rate": 0.04, "orders_generated": 7},
        {"segment": "far_away_customers", "conversion_rate": 0.01, "orders_generated": 1},
    ],
}

REQUIRED_KEYS = {"segment", "target_count", "confidence", "reason"}


def run(cmd, cwd=None, timeout=120):
    return subprocess.run(
        cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout,
        env={**os.environ, "NO_COLOR": "1"},
    )


KNOWN_SEGMENTS = ["nearby_repeat_customers", "new_customers", "far_away_customers"]
KNOWN_KEYS = ["segment", "target_count", "confidence", "reason",
              "discount_percent", "duration_minutes", "expected_orders",
              "action", "target_segment"]


def normalize(obj):
    """Repair underscores the CLI's markdown renderer strips.

    `nearby_repeat_customers` has paired underscores, so the renderer treats
    them as italics and drops them, yielding `nearbyrepeatcustomers`. The agent
    reasoned correctly; only the display layer mangled it. Match on the
    underscore-free form and restore the canonical spelling.
    """
    if not isinstance(obj, dict):
        return obj
    flat = {k.replace("_", "").lower(): v for k, v in obj.items()}
    out = {}
    for canon in KNOWN_KEYS:
        key = canon.replace("_", "").lower()
        if key in flat:
            out[canon] = flat[key]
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


def extract_json(text, want=REQUIRED_KEYS):
    """Pull the agent decision out of the CLI output.

    In --mode json the CLI wraps the reply in its own envelope, and the agent
    text may itself contain the JSON we want. So: collect every JSON object we
    can find (including ones nested inside string values), and prefer the one
    that actually carries the keys we need.
    """
    text = re.sub(r"```(?:json)?", "", text)
    found = []

    def harvest(blob):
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

    # The CLI may emit one JSON object per line.
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("{"):
            harvest(line)
    harvest(text)

    found = [normalize(o) for o in found]
    for obj in found:
        if want.issubset(obj.keys()):
            return obj
    return max(found, key=lambda d: len(str(d))) if found else None


def main() -> int:
    print("[1/4] Checking the Guild CLI is installed ...")
    if not shutil.which("guild"):
        print("  FAIL: `guild` not on PATH.  npm i @guildai/cli -g")
        return 1
    ver = run(["guild", "--version"])
    print(f"  OK — {ver.stdout.strip() or ver.stderr.strip()}")

    print("[2/4] Checking authentication ...")
    st = run(["guild", "auth", "status"])
    out = (st.stdout + st.stderr).strip()
    if st.returncode != 0 or "not" in out.lower() and "logged in" not in out.lower():
        print(f"  FAIL: not authenticated.\n{out}")
        print("\n  Run: guild auth login")
        return 1
    # Extract username from "✓ Authenticated as username (id)"
    username_match = re.search(r"as (\S+)", out)
    if not username_match:
        print(f"  FAIL: could not extract username from: {out}")
        return 1
    username = username_match.group(1)
    print(f"  OK — {out.splitlines()[0] if out else 'authenticated'}")

    print("[3/4] Checking the agent project ...")
    guild_json_path = AGENT_DIR / "guild.json"
    if not guild_json_path.exists():
        print(f"  FAIL: no guild.json in {AGENT_DIR.relative_to(ROOT)}")
        print("\n  Create the agent first:")
        print(f"    mkdir -p {AGENT_DIR.relative_to(ROOT)} && cd {AGENT_DIR.relative_to(ROOT)}")
        print("    guild agent init --name demand-analyst --template LLM")
        print('    guild agent save --message "initial" --wait')
        return 1
    print(f"  OK — agent project at {AGENT_DIR.relative_to(ROOT)}")

    print("[4/4] Invoking the agent with live marketplace state ...")
    message = json.dumps(LIVE_STATE, separators=(",", ":"))
    try:
        # From .claude/skills/guild-cli-workflow/skill.md:
        #     guild workspace chat --agent owner~agent-name --once "prompt"
        # Prompt is POSITIONAL, --once exits after the reply, stdin stays closed.
        # Requires the agent to be BOTH published and installed in the workspace:
        #     guild agent save --wait --publish
        #     guild workspace agent add owner~agent-name
        res = subprocess.run(
            ["guild", "workspace", "chat",
             "--agent", "riddhiman5~demand-analyst",
             "--workspace", "riddhiman5~marketplace-rescue",
             "--once", "--no-splash", message],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=180,
            env={**os.environ, "NO_COLOR": "1"},
        )
    except subprocess.TimeoutExpired:
        print("  FAIL: agent did not respond within 180s.")
        print("  The CLI may be waiting for interactive input. Try manually:")
        print(f"    cd {AGENT_DIR}")
        print("    guild agent test")
        return 1

    if res.returncode != 0:
        print(f"  FAIL: guild agent chat exited {res.returncode}")
        print((res.stdout + res.stderr).strip()[:2000])
        return 1

    raw = res.stdout.strip()
    print(f"  Raw response ({len(raw)} chars):\n    {raw[:600]}")

    parsed = extract_json(raw)
    if parsed is None:
        print("\n  FAIL: response contained no parseable JSON object.")
        print("  Tighten the agent's system prompt to return JSON only.")
        return 1

    missing = REQUIRED_KEYS - parsed.keys()
    if missing:
        print(f"\n  FAIL: JSON parsed but missing required keys: {sorted(missing)}")
        print(f"  Got: {sorted(parsed.keys())}")
        return 1

    print(f"\n  Parsed decision: {json.dumps(parsed, indent=2)}")
    print("\n  GUILD VERIFIED — agent ran and returned valid structured JSON.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
