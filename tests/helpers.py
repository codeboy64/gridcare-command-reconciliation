"""Small helpers shared by the tests."""

import copy
import json
from pathlib import Path

from reconciler.loader import build_scenario, parse_time
from reconciler.models import Settings
from reconciler.output import to_json_dict
from reconciler.reconcile import reconcile

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = ROOT / "data" / "sample_scenario.json"
EXPECTED = ROOT / "examples" / "sample_output.json"


def sample_data() -> dict:
    """A fresh copy of the sample scenario, safe to change in a test."""
    return json.loads(SAMPLE.read_text())


def run(data: dict, as_of: str | None = None, settings: Settings = Settings()) -> dict:
    """Run the whole tool on a scenario dict and return the JSON output."""
    scenario = build_scenario(copy.deepcopy(data), parse_time(as_of) if as_of else None)
    return to_json_dict(reconcile(scenario, settings))


def command(output: dict, version: str) -> dict:
    """Find a command in the output by its version, e.g. 'v1'."""
    return next(c for c in output["commands"] if c["command_id"].endswith(version))


def sources(output: dict, version: str) -> list[str]:
    """The message IDs in a command's history, in order."""
    return [entry["source"] for entry in command(output, version)["history"]]


def small_scenario(readings: list[tuple[str, float]], as_of: str) -> dict:
    """One 8,000 kW command, applied at 14:06:40, plus the given readings.

    readings: (observed time like "14:07:00", power in kW). Each reading
    arrives 2 seconds after it's taken.
    """
    def at(hms: str) -> str:
        return f"2026-08-12T{hms}Z"

    def event(event_id, event_type, hms, ref=True):
        e = {"event_id": event_id, "event_type": event_type,
             "controller_id": "ctrl-1", "occurred_at": at(hms),
             "received_at": at(hms)}
        if ref:
            e["command_ref"] = "cmd:v1"
        return e

    def plus_two_seconds(hms: str) -> str:
        h, m, s = (int(x) for x in hms.split(":"))
        total = h * 3600 + m * 60 + s + 2
        return f"{total // 3600:02}:{total % 3600 // 60:02}:{total % 60:02}"

    return {
        "as_of": at(as_of),
        "site": {"site_id": "site-1", "controller_id": "ctrl-1",
                 "baseline_power_kw": 10000},
        "command_requests": [{
            "request_id": "req-1", "idempotency_key": "cmd:v1",
            "site_id": "site-1", "controller_id": "ctrl-1",
            "received_at": at("14:00:00"), "target_max_power_kw": 8000,
            "effective_at": at("14:05:00"), "expires_at": at("14:30:00"),
        }],
        "controller_events": [
            event("e1", "controller_connected", "13:58:00", ref=False),
            event("e2", "command_retrieved", "14:06:00"),
            event("e3", "command_accepted", "14:06:10"),
            event("e4", "command_applied", "14:06:40"),
        ],
        "telemetry_measurements": [
            {"measurement_id": f"m{i}", "site_id": "site-1",
             "observed_at": at(hms), "received_at": at(plus_two_seconds(hms)),
             "power_kw": kw}
            for i, (hms, kw) in enumerate(readings, start=1)
        ],
    }


def add_command(data: dict, key: str, target_kw: float, effective: str, expires: str,
                applied: str, replaces: str | None = None) -> None:
    """Add a second command to a small_scenario, picked up, accepted, and applied.

    Times are like "14:15:00". The command arrives a minute before it starts,
    and the controller picks it up, accepts it, and applies it a few seconds
    apart, ending at `applied`.
    """
    def at(hms: str) -> str:
        return f"2026-08-12T{hms}Z"

    def seconds_before(hms: str, seconds: int) -> str:
        h, m, s = (int(x) for x in hms.split(":"))
        total = h * 3600 + m * 60 + s - seconds
        return f"{total // 3600:02}:{total % 3600 // 60:02}:{total % 60:02}"

    command = {
        "request_id": f"req-{key}", "idempotency_key": key,
        "site_id": "site-1", "controller_id": "ctrl-1",
        "received_at": at(seconds_before(effective, 60)),
        "target_max_power_kw": target_kw,
        "effective_at": at(effective), "expires_at": at(expires),
    }
    if replaces:
        command["replaces_idempotency_key"] = replaces
    data["command_requests"].append(command)
    for event_type, seconds in (("command_retrieved", 30), ("command_accepted", 25),
                                ("command_applied", 0)):
        hms = seconds_before(applied, seconds)
        data["controller_events"].append({
            "event_id": f"{key}-{event_type}", "event_type": event_type,
            "controller_id": "ctrl-1", "command_ref": key,
            "occurred_at": at(hms), "received_at": at(hms),
        })
