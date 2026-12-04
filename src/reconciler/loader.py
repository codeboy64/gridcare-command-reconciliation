"""Read the scenario file, check every message, and apply the "as of" cutoff.

Steps 1 and 2 of section 8 in DESIGN.md.
"""

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .models import (
    CONNECTION_EVENTS,
    EVENT_TO_STEP,
    Command,
    ControllerEvent,
    Reading,
)

KNOWN_EVENT_TYPES = CONNECTION_EVENTS | set(EVENT_TO_STEP)


class InvalidMessage(Exception):
    """A message that fails the general check (D9)."""


class ScenarioFileError(Exception):
    """The file as a whole can't be used (not JSON, or missing the basics)."""


@dataclass
class Scenario:
    """Everything the tool needs, after checking and the "as of" cutoff."""

    site_id: str
    controller_id: str
    baseline_power_kw: float
    as_of: datetime
    commands: list[Command]
    events: list[ControllerEvent]
    readings: list[Reading]
    rejected: list[dict]  # {"source": ..., "reason": ...}


def parse_time(value) -> datetime:
    """Turn '2026-08-12T14:00:00Z' into a datetime. Must include a timezone."""
    if not isinstance(value, str):
        raise InvalidMessage(f"timestamp is not text: {value!r}")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise InvalidMessage(f"timestamp can't be read: {value!r}") from None
    if parsed.tzinfo is None:
        raise InvalidMessage(f"timestamp has no timezone: {value!r}")
    return parsed


def load_scenario(path: str | Path, as_of: datetime | None = None) -> Scenario:
    """Load a scenario file. `as_of` overrides the file's own "as_of" time."""
    try:
        data = json.loads(Path(path).read_text())
    except OSError as problem:
        raise ScenarioFileError(f"can't read {path}: {problem}") from None
    except json.JSONDecodeError as problem:
        raise ScenarioFileError(f"{path} is not valid JSON: {problem}") from None
    return build_scenario(data, as_of)


def build_scenario(data: dict, as_of: datetime | None = None) -> Scenario:
    """Check every message and keep the ones received by the "as of" time."""
    site_id, controller_id, baseline_power_kw = _check_site(data)
    if as_of is None:
        try:
            as_of = parse_time(data.get("as_of"))
        except InvalidMessage as problem:
            raise ScenarioFileError(f"'as_of' is missing or invalid: {problem}") from None

    rejected: list[dict] = []

    def check_all(records, list_name, id_field, check):
        kept = []
        for position, record in enumerate(records):
            source = _source_name(record, id_field, list_name, position)
            try:
                kept.append(check(record))
            except InvalidMessage as problem:
                rejected.append({"source": source, "reason": str(problem)})
        return kept

    # A broken message is always listed as rejected, even if it arrived after
    # the "as of" time: when a message is broken we often can't trust its
    # received_at, so we can't reliably apply the cutoff to it.
    commands = check_all(
        data.get("command_requests", []), "command_requests", "request_id",
        lambda r: _check_command(r, site_id, controller_id),
    )
    events = check_all(
        data.get("controller_events", []), "controller_events", "event_id",
        lambda r: _check_event(r, controller_id),
    )
    readings = check_all(
        data.get("telemetry_measurements", []), "telemetry_measurements",
        "measurement_id", lambda r: _check_reading(r, site_id),
    )

    # Step 2: only use what had arrived by the "as of" time (D6).
    return Scenario(
        site_id=site_id,
        controller_id=controller_id,
        baseline_power_kw=baseline_power_kw,
        as_of=as_of,
        commands=[c for c in commands if c.received_at <= as_of],
        events=[e for e in events if e.received_at <= as_of],
        readings=[r for r in readings if r.received_at <= as_of],
        rejected=rejected,
    )


def _check_site(data) -> tuple[str, str, float]:
    """The basics the whole file needs. Without these, nothing can be checked."""
    if not isinstance(data, dict):
        raise ScenarioFileError("scenario file is not a JSON object")
    site = data.get("site")
    if not isinstance(site, dict):
        raise ScenarioFileError("scenario file is missing 'site'")
    for field in ("site_id", "controller_id"):
        if not isinstance(site.get(field), str) or not site[field]:
            raise ScenarioFileError(f"'site' is missing '{field}'")
    baseline = site.get("baseline_power_kw")
    if isinstance(baseline, bool) or not isinstance(baseline, (int, float)):
        raise ScenarioFileError("'site' is missing a numeric 'baseline_power_kw'")
    for list_name in ("command_requests", "controller_events",
                      "telemetry_measurements"):
        if not isinstance(data.get(list_name, []), list):
            raise ScenarioFileError(f"'{list_name}' is not a list")
    return site["site_id"], site["controller_id"], baseline


# --- The general check (D9), one function per message type ---------------


def _check_command(record, site_id, controller_id) -> Command:
    _require(record, ["request_id", "idempotency_key", "site_id",
                      "controller_id", "received_at", "target_max_power_kw",
                      "effective_at", "expires_at"])
    _same(record, "site_id", site_id)
    _same(record, "controller_id", controller_id)
    effective_at = parse_time(record["effective_at"])
    expires_at = parse_time(record["expires_at"])
    if expires_at <= effective_at:
        raise InvalidMessage("expires_at is not after effective_at")
    return Command(
        request_id=_text(record, "request_id"),
        idempotency_key=_text(record, "idempotency_key"),
        received_at=parse_time(record["received_at"]),
        target_max_power_kw=_number(record, "target_max_power_kw"),
        effective_at=effective_at,
        expires_at=expires_at,
        replaces_idempotency_key=_optional_text(record, "replaces_idempotency_key"),
    )


def _check_event(record, controller_id) -> ControllerEvent:
    _require(record, ["event_id", "event_type", "controller_id",
                      "occurred_at", "received_at"])
    _same(record, "controller_id", controller_id)
    event_type = record["event_type"]
    if event_type not in KNOWN_EVENT_TYPES:
        raise InvalidMessage(f"unknown event type: {event_type!r}")
    if event_type in EVENT_TO_STEP:
        _require(record, ["command_ref"])
    return ControllerEvent(
        event_id=_text(record, "event_id"),
        event_type=event_type,
        occurred_at=parse_time(record["occurred_at"]),
        received_at=parse_time(record["received_at"]),
        command_ref=_optional_text(record, "command_ref"),
    )


def _check_reading(record, site_id) -> Reading:
    _require(record, ["measurement_id", "site_id", "observed_at",
                      "received_at", "power_kw"])
    _same(record, "site_id", site_id)
    return Reading(
        measurement_id=_text(record, "measurement_id"),
        observed_at=parse_time(record["observed_at"]),
        received_at=parse_time(record["received_at"]),
        power_kw=_number(record, "power_kw"),
    )


# --- Small helpers ---------------------------------------------------------


def _require(record, fields):
    if not isinstance(record, dict):
        raise InvalidMessage("message is not an object")
    missing = [f for f in fields if record.get(f) is None]
    if missing:
        raise InvalidMessage(f"missing field(s): {', '.join(missing)}")


def _same(record, field, expected):
    if record[field] != expected:
        raise InvalidMessage(
            f"{field} is {record[field]!r}, expected {expected!r}")


def _text(record, field) -> str:
    value = record[field]
    if not isinstance(value, str) or not value:
        raise InvalidMessage(f"{field} is not text: {value!r}")
    return value


def _optional_text(record, field) -> str | None:
    """A field that may be left out, but must be text if it's there."""
    if record.get(field) is None:
        return None
    return _text(record, field)


def _number(record, field) -> float:
    value = record[field]
    # bool is a kind of int in Python, so rule it out explicitly.
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise InvalidMessage(f"{field} is not a number: {value!r}")
    return value


def _source_name(record, id_field, list_name, position) -> str:
    if isinstance(record, dict) and isinstance(record.get(id_field), str):
        return record[id_field]
    return f"{list_name}[{position}]"
