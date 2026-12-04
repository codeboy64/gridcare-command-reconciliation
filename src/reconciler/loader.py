"""Read the scenario file, check every message, and apply the "as of" cutoff.

Steps 1 and 2 of section 8 in DESIGN.md.
"""

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .models import CONNECTION_EVENTS, EVENT_TO_STEP, Command, ControllerEvent, Reading


class InvalidMessage(Exception):
    """One message fails the check (D9). It gets rejected; the rest carry on."""


class ScenarioFileError(Exception):
    """The whole file can't be used: not JSON, or missing the basics."""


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
    rejected: list[dict]


def load_scenario(path, as_of=None) -> Scenario:
    """Read the file. `as_of` overrides the file's own "as_of" time."""
    try:
        data = json.loads(Path(path).read_text())
    except OSError as problem:
        raise ScenarioFileError(f"can't read {path}: {problem}") from None
    except json.JSONDecodeError as problem:
        raise ScenarioFileError(f"{path} is not valid JSON: {problem}") from None
    return build_scenario(data, as_of)


def build_scenario(data, as_of=None) -> Scenario:
    # The basics the whole file needs. Without these we can't check anything.
    if not isinstance(data, dict) or not isinstance(data.get("site"), dict):
        raise ScenarioFileError("scenario file is missing 'site'")
    site = data["site"]
    if not isinstance(site.get("site_id"), str) or not isinstance(site.get("controller_id"), str):
        raise ScenarioFileError("'site' is missing 'site_id' or 'controller_id'")
    if not is_number(site.get("baseline_power_kw")):
        raise ScenarioFileError("'site' is missing a numeric 'baseline_power_kw'")
    if as_of is None:
        try:
            as_of = parse_time(data.get("as_of"))
        except InvalidMessage:
            raise ScenarioFileError("'as_of' is missing or invalid") from None

    # Step 1: check every message (D9).
    commands, bad_commands = check_messages(
        data.get("command_requests", []), check_command, "request_id", site)
    events, bad_events = check_messages(
        data.get("controller_events", []), check_event, "event_id", site)
    readings, bad_readings = check_messages(
        data.get("telemetry_measurements", []), check_reading, "measurement_id", site)

    # Step 2: only keep what had arrived by the "as of" time (D6).
    # (Rejected messages are always listed: if a message is broken, we
    # can't trust its received_at.)
    return Scenario(
        site_id=site["site_id"],
        controller_id=site["controller_id"],
        baseline_power_kw=site["baseline_power_kw"],
        as_of=as_of,
        commands=[c for c in commands if c.received_at <= as_of],
        events=[e for e in events if e.received_at <= as_of],
        readings=[r for r in readings if r.received_at <= as_of],
        rejected=bad_commands + bad_events + bad_readings,
    )


def check_messages(records, check, id_field, site):
    """Run each message through its check. Keep the good ones, list the bad ones."""
    if not isinstance(records, list):
        raise ScenarioFileError(f"expected a list of messages, got {type(records).__name__}")
    good, rejected = [], []
    for record in records:
        try:
            good.append(check(record, site))
        except InvalidMessage as problem:
            source = record.get(id_field, "unknown") if isinstance(record, dict) else "unknown"
            rejected.append({"source": source, "reason": str(problem)})
    return good, rejected


# --- The check for each kind of message (D9) --------------------------------


def check_command(record, site) -> Command:
    require(record, ["request_id", "idempotency_key", "site_id", "controller_id",
                     "received_at", "target_max_power_kw", "effective_at", "expires_at"])
    if record["site_id"] != site["site_id"]:
        raise InvalidMessage(f"wrong site: {record['site_id']!r}")
    if record["controller_id"] != site["controller_id"]:
        raise InvalidMessage(f"wrong controller: {record['controller_id']!r}")
    if not is_number(record["target_max_power_kw"]):
        raise InvalidMessage("target_max_power_kw is not a number")

    effective_at = parse_time(record["effective_at"])
    expires_at = parse_time(record["expires_at"])
    if expires_at <= effective_at:
        raise InvalidMessage("expires_at is not after effective_at")

    replaces = record.get("replaces_idempotency_key")
    if replaces is not None and not isinstance(replaces, str):
        raise InvalidMessage("replaces_idempotency_key is not text")

    return Command(
        request_id=record["request_id"],
        idempotency_key=record["idempotency_key"],
        received_at=parse_time(record["received_at"]),
        target_max_power_kw=record["target_max_power_kw"],
        effective_at=effective_at,
        expires_at=expires_at,
        replaces_idempotency_key=replaces,
    )


def check_event(record, site) -> ControllerEvent:
    require(record, ["event_id", "event_type", "controller_id", "occurred_at", "received_at"])
    if record["controller_id"] != site["controller_id"]:
        raise InvalidMessage(f"wrong controller: {record['controller_id']!r}")

    event_type = record["event_type"]
    is_command_event = event_type in EVENT_TO_STEP
    if not is_command_event and event_type not in CONNECTION_EVENTS:
        raise InvalidMessage(f"unknown event type: {event_type!r}")
    if is_command_event and not isinstance(record.get("command_ref"), str):
        raise InvalidMessage("command event has no command_ref")

    return ControllerEvent(
        event_id=record["event_id"],
        event_type=event_type,
        occurred_at=parse_time(record["occurred_at"]),
        received_at=parse_time(record["received_at"]),
        command_ref=record.get("command_ref"),
    )


def check_reading(record, site) -> Reading:
    require(record, ["measurement_id", "site_id", "observed_at", "received_at", "power_kw"])
    if record["site_id"] != site["site_id"]:
        raise InvalidMessage(f"wrong site: {record['site_id']!r}")
    if not is_number(record["power_kw"]):
        raise InvalidMessage("power_kw is not a number")

    return Reading(
        measurement_id=record["measurement_id"],
        observed_at=parse_time(record["observed_at"]),
        received_at=parse_time(record["received_at"]),
        power_kw=record["power_kw"],
    )


# --- Three small helpers ------------------------------------------------------


def require(record, fields):
    """The message must be an object with all these fields filled in."""
    if not isinstance(record, dict):
        raise InvalidMessage("message is not an object")
    missing = [name for name in fields if record.get(name) is None]
    if missing:
        raise InvalidMessage(f"missing field(s): {', '.join(missing)}")


def is_number(value) -> bool:
    # True/False count as numbers in Python, so rule them out.
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def parse_time(value) -> datetime:
    """Turn '2026-08-12T14:00:00Z' into a datetime. It must have a timezone."""
    if not isinstance(value, str):
        raise InvalidMessage(f"timestamp is not text: {value!r}")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise InvalidMessage(f"timestamp can't be read: {value!r}") from None
    if parsed.tzinfo is None:
        raise InvalidMessage(f"timestamp has no timezone: {value!r}")
    return parsed
