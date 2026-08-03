"""
RocketRide — the action layer.

Executes the launch_marketplace_offer pipeline on RocketRide Cloud. The pipeline
run is real: we open a WebSocket session, start the pipeline, send the offer
payload, read the server's response, and terminate the task.

The customer-facing side of the offer is simulated (this is a hackathon, there
is no real delivery marketplace), but RocketRide genuinely executes. If it
cannot, this raises ActionUnavailable rather than printing a fake success.
"""
from __future__ import annotations

import json
import sys
import uuid

from backend import config
from backend.models import StrategistDecision


class ActionUnavailable(RuntimeError):
    """RocketRide is unconfigured, unreachable, or the pipeline failed."""


if sys.version_info < (3, 11):
    raise RuntimeError(
        f"rocketride requires Python 3.11+ (you are on {sys.version.split()[0]}). "
        "PyPI metadata says 3.10 but the package imports typing.NotRequired."
    )

try:
    from rocketride import AuthenticationException, RocketRideClient
except ImportError as e:  # pragma: no cover
    raise ActionUnavailable(f"rocketride not installed: {e}") from e


def new_campaign_id() -> str:
    return f"MR-{uuid.uuid4().hex[:6].upper()}"


async def health() -> dict:
    """Cheap auth + reachability check. Real round trip to the server."""
    if not config.ROCKETRIDE_APIKEY:
        raise ActionUnavailable(
            "ROCKETRIDE_APIKEY is not set. Get it from the RocketRide dashboard "
            "under Settings > API Keys and put it in .env."
        )
    client = RocketRideClient(uri=config.ROCKETRIDE_URI,
                              auth=config.ROCKETRIDE_APIKEY,
                              module="marketplace-rescue")
    try:
        await client.connect()
        services = await client.get_services()
        return {"ok": True, "uri": config.ROCKETRIDE_URI,
                "service_count": len(services) if isinstance(services, dict) else 0}
    except AuthenticationException as e:
        raise ActionUnavailable("RocketRide rejected the API key.") from e
    except Exception as e:
        raise ActionUnavailable(f"{type(e).__name__}: {e}") from e
    finally:
        try:
            await client.disconnect()
        except Exception:
            pass


async def launch_offer(restaurant_id: str, decision: StrategistDecision) -> dict:
    """Run the pipeline. Returns {campaign_id, status, token, raw}."""
    if not config.ROCKETRIDE_APIKEY:
        raise ActionUnavailable("ROCKETRIDE_APIKEY is not set.")
    if not config.ROCKETRIDE_PIPELINE.exists():
        raise ActionUnavailable(
            f"Pipeline not found at {config.ROCKETRIDE_PIPELINE}. "
            "Author it in the RocketRide VS Code extension or hand-write the JSON."
        )

    campaign_id = new_campaign_id()
    payload = json.dumps({
        "campaign_id": campaign_id,
        "restaurant_id": restaurant_id,
        "action": decision.action,
        "discount_percent": decision.discount_percent,
        "target_segment": decision.target_segment,
        "target_count": decision.target_count,
        "duration_minutes": decision.duration_minutes,
    })

    client = RocketRideClient(uri=config.ROCKETRIDE_URI,
                              auth=config.ROCKETRIDE_APIKEY,
                              module="marketplace-rescue")
    token = ""
    try:
        await client.connect()
        started = await client.use(filepath=str(config.ROCKETRIDE_PIPELINE))
        token = started.get("token", "")
        if not token:
            raise ActionUnavailable(f"Pipeline started but returned no token: {started!r}")

        result = await client.send(
            token, payload,
            objinfo={"name": f"{campaign_id}.json"},
            mimetype="application/json",
        )
        status = await client.get_task_status(token)

        return {
            "campaign_id": campaign_id,
            "status": "executed",
            "token": token,
            "generated_copy": _extract_text(result),
            "raw": {"result": _jsonable(result), "task_status": _jsonable(status)},
        }
    except AuthenticationException as e:
        raise ActionUnavailable("RocketRide rejected the API key.") from e
    except ActionUnavailable:
        raise
    except Exception as e:
        raise ActionUnavailable(f"Pipeline execution failed: {type(e).__name__}: {e}") from e
    finally:
        try:
            if token:
                await client.terminate(token)
        except Exception:
            pass
        try:
            await client.disconnect()
        except Exception:
            pass


def _extract_text(result) -> str:
    """Pull generated copy out of the pipeline response, if there is any.

    The plain acknowledgement pipeline returns only file metadata; the LLM
    pipeline returns model output. The exact key varies, so probe the likely
    ones and fall back to empty — an empty string simply means the UI keeps
    showing its own draft. Never guesses, never fabricates.
    """
    if isinstance(result, str):
        return result.strip()
    if not isinstance(result, dict):
        return ""

    for key in ("answer", "answers", "text", "response", "output", "content"):
        val = result.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
        if isinstance(val, list) and val and isinstance(val[0], str):
            return val[0].strip()
        if isinstance(val, dict):
            nested = _extract_text(val)
            if nested:
                return nested

    data = result.get("data")
    if isinstance(data, dict):
        return _extract_text(data)
    return ""


def _jsonable(obj):
    """Server payloads are dict-like but may contain non-serialisable bits."""
    try:
        json.dumps(obj)
        return obj
    except (TypeError, ValueError):
        return str(obj)
