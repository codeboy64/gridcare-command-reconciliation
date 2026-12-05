"""Read the scenario file and get the messages ready for the core logic.

What it does, in order:
1. Checks the file has its site details and "as of" time. If not, it stops
   with one clear error.
2. Checks every message (D9): required fields are there, timestamps can be
   read, the event type is known, and it's for this site. A message that
   fails is listed as rejected, with the reason, and the rest carry on.
3. Keeps only the messages that had arrived by the "as of" time (D6).

What it doesn't do: remove duplicates. Each copy is a valid message on its
own, so duplicates are handled in reconcile.py.

These are steps 1 and 2 of section 8 in DESIGN.md.
"""

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .models import CONNECTION_EVENTS, EVENT_TO_STEP, Command, ControllerEvent, Reading


class InvalidMessage(Exception):
    """One message fails the check (D9). It gets rejected; the rest carry on."""


class ScenarioFileError(Exception):
    """The whole file can't be used: can't be read, not JSON, or no site details."""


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
    try:
        site = data["site"]
        site_id, controller_id = site["site_id"], site["controller_id"]
        if as_of is None:
            as_of = parse_time(data["as_of"])
    except (KeyError, TypeError, InvalidMessage):
        raise ScenarioFileError("scenario file is missing its site details or as_of") from None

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
        site_id=site_id,
        controller_id=controller_id,
        baseline_power_kw=site.get("baseline_power_kw"),
        as_of=as_of,
        commands=[c for c in commands if c.received_at <= as_of],
        events=[e for e in events if e.received_at <= as_of],
        readings=[r for r in readings if r.received_at <= as_of],
        rejected=bad_commands + bad_events + bad_readings,
    )


def check_messages(records, check, id_field, site):
    """Run each message through its check. Keep the good ones, list the bad ones."""
    good, rejected = [], []
    for record in records:
        try:
            good.append(check(record, site))
        except InvalidMessage as problem:
            source = record.get(id_field, "unknown") if isinstance(record, dict) else "unknown"
            rejected.append({"source": source, "reason": str(problem)})
    return good, rejected


# --- The check for each kind of message (D9) --------------------------------
# Each check: required fields are there, it's for this site, and its
# timestamps can be read.


def check_command(record, site) -> Command:
    require(record, ["request_id", "idempotency_key", "site_id", "controller_id",
                     "received_at", "target_max_power_kw", "effective_at", "expires_at"])
    if record["site_id"] != site["site_id"] or record["controller_id"] != site["controller_id"]:
        raise InvalidMessage("for a different site or controller")
    return Command(
        request_id=record["request_id"],
        idempotency_key=record["idempotency_key"],
        received_at=parse_time(record["received_at"]),
        target_max_power_kw=record["target_max_power_kw"],
        effective_at=parse_time(record["effective_at"]),
        expires_at=parse_time(record["expires_at"]),
        replaces_idempotency_key=record.get("replaces_idempotency_key"),
    )


def check_event(record, site) -> ControllerEvent:
    require(record, ["event_id", "event_type", "controller_id", "occurred_at", "received_at"])
    if record["controller_id"] != site["controller_id"]:
        raise InvalidMessage("for a different controller")
    event_type = record["event_type"]
    if event_type not in EVENT_TO_STEP and event_type not in CONNECTION_EVENTS:
        raise InvalidMessage(f"unknown event type: {event_type!r}")
    if event_type in EVENT_TO_STEP:
        require(record, ["command_ref"])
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
        raise InvalidMessage("for a different site")
    return Reading(
        measurement_id=record["measurement_id"],
        observed_at=parse_time(record["observed_at"]),
        received_at=parse_time(record["received_at"]),
        power_kw=record["power_kw"],
    )


# --- Two small helpers --------------------------------------------------------


def require(record, fields):
    """The message must be an object with all these fields filled in."""
    if not isinstance(record, dict):
        raise InvalidMessage("message is not an object")
    missing = [name for name in fields if record.get(name) is None]
    if missing:
        raise InvalidMessage(f"missing field(s): {', '.join(missing)}")


def parse_time(value) -> datetime:
    """Turn '2026-08-12T14:00:00Z' into a datetime. It must have a timezone."""
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        raise InvalidMessage(f"timestamp can't be read: {value!r}") from None
    if parsed.tzinfo is None:
        raise InvalidMessage(f"timestamp has no timezone: {value!r}")
    return parsed
