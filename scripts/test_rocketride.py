#!/usr/bin/env python3
"""
VERIFICATION 3/4 — RocketRide (Cloud mode)

Proves a real authenticated connection to RocketRide Cloud and a real server
response — not printed text.

Run:  python3 scripts/test_rocketride.py

⚠️  REQUIRES PYTHON 3.11+.
    The rocketride package declares requires_python>=3.10 but actually imports
    typing.NotRequired, which only exists in 3.11. On 3.10 it fails at import
    with: ImportError: cannot import name 'NotRequired' from 'typing'.
    Verified 2026-08-03 against rocketride 1.3.0. Check with: python3 -V

⚠️  ENV VAR NAME: the SDK reads ROCKETRIDE_APIKEY (no underscore between API and
    KEY) and ROCKETRIDE_URI. This script accepts ROCKETRIDE_API_KEY too and
    normalises it, but set ROCKETRIDE_APIKEY to match the SDK.

API surface from docs.rocketride.org/develop/python:
  RocketRideClient(uri=..., auth=...)   async context manager
  client.get_services()                 -> dict   (lightweight auth check)
  client.use(filepath=...)              -> {"token": ...}
  client.send(token, data, ...)         -> result
  client.terminate(token)
"""
import asyncio
import os
import sys
from pathlib import Path

if sys.version_info < (3, 11):
    print(f"FAIL: rocketride needs Python 3.11+. You are on {sys.version.split()[0]}.")
    print("      Despite what PyPI metadata says. Install 3.11+ and re-create the venv:")
    print("        brew install python@3.12")
    print("        python3.12 -m venv .venv && source .venv/bin/activate")
    print("        pip install -r requirements.txt")
    sys.exit(1)

ROOT = Path(__file__).resolve().parent.parent
try:
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
except ImportError:
    pass

# Normalise the two spellings before importing the SDK, which reads env at init.
if not os.environ.get("ROCKETRIDE_APIKEY") and os.environ.get("ROCKETRIDE_API_KEY"):
    os.environ["ROCKETRIDE_APIKEY"] = os.environ["ROCKETRIDE_API_KEY"]

URI = os.environ.get("ROCKETRIDE_URI", "https://api.rocketride.ai")
KEY = os.environ.get("ROCKETRIDE_APIKEY", "").strip()
PIPELINE = ROOT / "rocketride" / "launch_marketplace_offer.json"

try:
    from rocketride import RocketRideClient
    from rocketride.core.exceptions import ExecutionException
    from rocketride import AuthenticationException
except ImportError as e:
    print(f"FAIL: cannot import rocketride: {e}")
    print("      pip install rocketride")
    sys.exit(1)


async def run() -> int:
    if not KEY:
        print("FAIL: ROCKETRIDE_APIKEY is not set.")
        print()
        print("  Get it from the RocketRide dashboard -> Settings -> API Keys")
        print("  Then add to .env:   ROCKETRIDE_APIKEY=<key>")
        print()
        print("  Not inventing one.")
        return 1

    print(f"[1/3] Connecting to {URI} ...")
    try:
        client = RocketRideClient(uri=URI, auth=KEY, module="marketplace-rescue-verify")
        await client.connect()
    except AuthenticationException:
        print("  FAIL: authentication rejected. The API key is wrong, expired, or revoked.")
        return 1
    except Exception as e:
        print(f"  FAIL: {type(e).__name__}: {e}")
        if "HTTP 200" in str(e):
            print()
            print("  HTTP 200 on a WebSocket upgrade means you reached a web page,")
            print("  not the engine. The Cloud endpoint is api.rocketride.ai —")
            print("  cloud.rocketride.ai is the console. Set in .env:")
            print("      ROCKETRIDE_URI=https://api.rocketride.ai")
        return 1

    info = client.get_connection_info()
    print(f"  OK — connected: {info}")

    try:
        print("[2/3] Asking the server what it can do (real round trip) ...")
        try:
            services = await client.get_services()
        except Exception as e:
            print(f"  FAIL: {type(e).__name__}: {e}")
            return 1

        if not isinstance(services, dict) or not services:
            print(f"  FAIL: expected a service map, got {type(services).__name__}: {services!r}")
            return 1
        names = list(services.keys())
        print(f"  OK — server returned {len(names)} services, e.g. {names[:6]}")

        print("[3/3] Executing a pipeline ...")
        if not PIPELINE.exists():
            print(f"  SKIPPED — no pipeline at {PIPELINE.relative_to(ROOT)} yet.")
            print("  Connection and auth are confirmed working, which is what this stage")
            print("  needed to prove. Build the pipeline next, then re-run.")
            print("\n  ROCKETRIDE PARTIALLY VERIFIED — auth + round trip OK, pipeline pending.")
            return 0

        try:
            result = await client.use(filepath=str(PIPELINE))
            token = result["token"]
            print(f"  OK — pipeline started, token={token}")

            out = await client.send(
                token,
                '{"restaurant_id":"PROBE","discount_percent":15,'
                '"target_segment":"nearby_repeat_customers",'
                '"target_count":180,"duration_minutes":45}',
                objinfo={"name": "offer.json"},
                mimetype="application/json",
            )
            print(f"  OK — pipeline returned: {out}")

            status = await client.get_task_status(token)
            print(f"  Task status: {status}")

            await client.terminate(token)
        except ExecutionException as e:
            print(f"  FAIL: pipeline execution failed: {e}")
            return 1
        except Exception as e:
            print(f"  FAIL: {type(e).__name__}: {e}")
            return 1

        print("\n  ROCKETRIDE VERIFIED — real workflow execution with a real response.")
        return 0
    finally:
        await client.disconnect()


if __name__ == "__main__":
    sys.exit(asyncio.run(run()))
