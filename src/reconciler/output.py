"""Turn a Result into the operator-facing JSON (step 11, section 9)."""

from dataclasses import asdict
from datetime import datetime, timezone

from .reconcile import CommandState, Result


def to_json_dict(result: Result) -> dict:
    scenario = result.scenario
    return {
        "site_id": scenario.site_id,
        "as_of": _time(scenario.as_of),
        "settings": asdict(result.settings),
        "active_command": _active_command(result),
        "controller": {
            "controller_id": scenario.controller_id,
            "online": result.controller_online,
            "history": [_entry(e) for e in result.controller_history],
        },
        "commands": [_command(state) for state in result.commands],
        "readings": [
            {
                "measurement_id": r.measurement_id,
                "observed_at": _time(r.observed_at),
                "power_kw": r.power_kw,
                "note": "; ".join(result.reading_notes[r.measurement_id]),
            }
            for r in result.readings
        ],
        "skipped": result.skipped,
        "rejected": scenario.rejected,
        "warnings": result.warnings,
    }


def _active_command(result: Result) -> dict | None:
    active = result.active
    if active is None:
        return None
    latest = result.latest_reading
    return {
        "command_id": active.key,
        "target_max_power_kw": active.command.target_max_power_kw,
        "effective_at": _time(active.command.effective_at),
        "expires_at": _time(active.command.expires_at),
        "status": active.status,
        "compliance": result.compliance,
        "compliance_reason": result.compliance_reason,
        "replacement_pending": result.replacement_pending,
        "latest_reading": None if latest is None else {
            "measurement_id": latest.measurement_id,
            "observed_at": _time(latest.observed_at),
            "power_kw": latest.power_kw,
            "age_seconds": int(
                (result.scenario.as_of - latest.observed_at).total_seconds()),
        },
    }


def _command(state: CommandState) -> dict:
    command = {
        "command_id": state.key,
        "target_max_power_kw": state.command.target_max_power_kw,
        "status": state.status,
    }
    if state.command.replaces_idempotency_key:
        command["replaces"] = state.command.replaces_idempotency_key
    if state.replaced_by:
        command["replaced_by"] = state.replaced_by
    command["history"] = [_entry(e) for e in state.history]
    return command


def _entry(entry: dict) -> dict:
    """A history entry with its time written as text."""
    return {**entry, "at": _time(entry["at"])}


def _time(value: datetime) -> str:
    """Always print UTC, like the input: 2026-08-12T14:18:30Z."""
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
