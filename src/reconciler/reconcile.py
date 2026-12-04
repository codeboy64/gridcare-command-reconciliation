"""The core logic: steps 3 to 10 of section 8 in DESIGN.md.

Takes a checked Scenario and works out each command's status, the
controller's connection, and the active command's compliance.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .loader import Scenario
from .models import (
    CONNECTION_EVENTS,
    EVENT_TO_STEP,
    STEP_ORDER,
    Command,
    Compliance,
    ControllerEvent,
    Reading,
    Settings,
    Status,
)


@dataclass
class CommandState:
    """Everything we know about one command as we walk through the messages."""

    command: Command
    status: Status = Status.RECEIVED
    history: list[dict] = field(default_factory=list)
    applied_at: datetime | None = None
    replaced_at: datetime | None = None
    replaced_by: str | None = None

    @property
    def key(self) -> str:
        return self.command.idempotency_key

    @property
    def has_ended(self) -> bool:
        return self.status in (Status.REPLACED, Status.EXPIRED)


@dataclass
class Result:
    """What the tool found. output.py turns this into JSON."""

    scenario: Scenario
    settings: Settings
    commands: list[CommandState]
    controller_online: bool | None
    controller_history: list[dict]
    readings: list[Reading]
    reading_notes: dict[str, list[str]]
    active: CommandState | None
    replacement_pending: str | None
    latest_reading: Reading | None
    compliance: Compliance | None
    compliance_reason: str | None
    skipped: list[dict]
    warnings: list[str]


def reconcile(scenario: Scenario, settings: Settings = Settings()) -> Result:
    skipped: list[dict] = []
    warnings: list[str] = []

    # Step 3: remove duplicates (D7).
    commands = _unique_commands(scenario.commands, skipped, warnings)
    events = _unique_by_id(scenario.events, "event_id", "event", skipped, warnings)
    readings = _unique_by_id(
        scenario.readings, "measurement_id", "measurement", skipped, warnings)

    states = {c.idempotency_key: CommandState(c) for c in commands}
    for state in states.values():
        state.history.append({
            "at": state.command.received_at,
            "status": Status.RECEIVED,
            "source": state.command.request_id,
        })
    for state in states.values():
        replaced = state.command.replaces_idempotency_key
        if replaced is not None and replaced not in states:
            warnings.append(
                f"{state.key} replaces {replaced}, which was never received")

    # Step 4: put events and readings in order of when they happened (D6).
    # Ties are broken by kind and ID, so the result never depends on the
    # order messages arrived in.
    timeline = sorted(events + readings, key=_when)

    # Steps 5 to 7: walk through everything in time order.
    controller_online: bool | None = None
    controller_history: list[dict] = []
    confirmed_by: dict[str, str] = {}  # measurement_id -> command key

    for item in timeline:
        if isinstance(item, Reading):
            _check_confirmation(item, states, settings, confirmed_by)
        elif item.event_type in CONNECTION_EVENTS:
            controller_online = item.event_type == "controller_connected"
            controller_history.append({
                "at": item.occurred_at,
                "event": "connected" if controller_online else "disconnected",
                "source": item.event_id,
            })
        else:
            _apply_command_event(item, states, warnings)

    # Step 8: check expiry (D10).
    for state in states.values():
        if not state.has_ended and scenario.as_of >= state.command.expires_at:
            state.status = Status.EXPIRED
            state.history.append({
                "at": state.command.expires_at,
                "status": Status.EXPIRED,
                "source": "expires_at",
            })

    # Step 9: pick the active command (D12).
    active = _pick_active(states, scenario.as_of)
    replacement_pending = None
    if active is not None:
        for state in states.values():
            if (state.command.replaces_idempotency_key == active.key
                    and not state.has_ended):
                replacement_pending = state.key

    # Step 10: compliance for the active command (D2, D3, D4, D13).
    latest = max(readings, key=lambda r: r.observed_at, default=None)
    compliance, reason = (None, None)
    if active is not None:
        compliance, reason = _compliance(active, latest, scenario.as_of, settings)

    for state in states.values():
        state.history.sort(key=lambda entry: entry["at"])

    return Result(
        scenario=scenario,
        settings=settings,
        commands=sorted(states.values(), key=lambda s: s.command.received_at),
        controller_online=controller_online,
        controller_history=controller_history,
        readings=sorted(readings, key=lambda r: r.observed_at),
        reading_notes=_reading_notes(readings, latest, confirmed_by),
        active=active,
        replacement_pending=replacement_pending,
        latest_reading=latest,
        compliance=compliance,
        compliance_reason=reason,
        skipped=skipped,
        warnings=warnings,
    )


def _when(item):
    """Sort key: time it happened, then events before readings, then ID."""
    if isinstance(item, Reading):
        return (item.observed_at, 1, item.measurement_id)
    return (item.occurred_at, 0, item.event_id)


# --- Step 3: duplicates ---------------------------------------------------


def _unique_commands(commands, skipped, warnings) -> list[Command]:
    """Same key + same content = one command. Same key + different = warn."""
    kept: dict[str, Command] = {}
    for command in sorted(commands, key=lambda c: (c.received_at, c.request_id)):
        first = kept.get(command.idempotency_key)
        if first is None:
            kept[command.idempotency_key] = command
        elif _same_content(first, command):
            skipped.append({
                "source": command.request_id,
                "reason": f"duplicate of {first.request_id} (same key, same content)",
            })
        else:
            skipped.append({
                "source": command.request_id,
                "reason": f"conflicts with {first.request_id} (same key, "
                          f"different content); kept {first.request_id}",
            })
            warnings.append(
                f"{command.request_id} has the same key as {first.request_id} "
                f"but different content; kept {first.request_id}")
    return list(kept.values())


def _same_content(a: Command, b: Command) -> bool:
    return (a.target_max_power_kw, a.effective_at, a.expires_at,
            a.replaces_idempotency_key) == (
            b.target_max_power_kw, b.effective_at, b.expires_at,
            b.replaces_idempotency_key)


def _unique_by_id(items, id_field, label, skipped, warnings):
    """Keep the first copy of each event or reading ID to arrive."""
    kept: dict[str, object] = {}
    for item in sorted(items, key=lambda i: (i.received_at, getattr(i, id_field))):
        item_id = getattr(item, id_field)
        first = kept.get(item_id)
        if first is None:
            kept[item_id] = item
            continue
        skipped.append({
            "source": item_id,
            "reason": f"duplicate {label} ID (second copy, received "
                      f"{item.received_at:%H:%M:%S})",
        })
        # Compare everything except when it arrived.
        if _without_received(first) != _without_received(item):
            warnings.append(
                f"two copies of {item_id} have different content; kept the first")
    return list(kept.values())


def _without_received(item):
    values = dict(vars(item))
    values.pop("received_at")
    return values


# --- Steps 5 and 6: controller events ---------------------------------------


def _apply_command_event(event: ControllerEvent, states, warnings) -> None:
    """Move a command's status forward, or note that the event changed nothing."""
    state = states.get(event.command_ref)
    if state is None:
        warnings.append(
            f"{event.event_id} refers to {event.command_ref}, "
            f"which was never received")
        return

    step = EVENT_TO_STEP[event.event_type]
    delay = event.received_at - event.occurred_at

    if state.has_ended:
        state.history.append(_no_change(
            event, f"{event.event_type}, no change: command already "
                   f"{state.status}", delay))
        return
    if STEP_ORDER[step] <= STEP_ORDER[state.status]:
        state.history.append(_no_change(
            event, f"{event.event_type}, no change: already {state.status}", delay))
        return

    # The status moves forward.
    state.status = step
    state.history.append(
        {"at": event.occurred_at, "status": step, "source": event.event_id})

    if step is Status.APPLIED:
        state.applied_at = event.occurred_at
        _replace_old_command(state, event, states)


def _replace_old_command(new: CommandState, event, states) -> None:
    """When a replacement is applied, the old command becomes replaced (D5)."""
    old = states.get(new.command.replaces_idempotency_key)
    if old is None or old.has_ended:
        return
    old.status = Status.REPLACED
    old.replaced_at = event.occurred_at
    old.replaced_by = new.key
    old.history.append({
        "at": event.occurred_at,
        "status": Status.REPLACED,
        "source": event.event_id,
        "note": f"replaced by {new.key}",
    })


def _no_change(event, note, delay: timedelta) -> dict:
    return {
        "at": event.occurred_at,
        "source": event.event_id,
        "note": note,
        "arrived_after_seconds": int(delay.total_seconds()),
    }


# --- Step 7: confirmation ---------------------------------------------------


def _check_confirmation(reading, states, settings, confirmed_by) -> None:
    """A reading taken after "applied" and within the limit confirms it (D1)."""
    for state in states.values():
        if state.status is not Status.APPLIED:
            continue
        if reading.observed_at < state.applied_at:
            continue
        if reading.power_kw <= _limit(state.command, settings):
            state.status = Status.CONFIRMED
            state.history.append({
                "at": reading.observed_at,
                "status": Status.CONFIRMED,
                "source": reading.measurement_id,
                "note": f"{reading.power_kw:,.0f} kW",
            })
            confirmed_by[reading.measurement_id] = state.key


def _limit(command: Command, settings: Settings) -> float:
    return command.target_max_power_kw * (1 + settings.tolerance_percent / 100)


# --- Steps 9 and 10: active command and compliance --------------------------


def _pick_active(states, as_of) -> CommandState | None:
    """Applied or confirmed, not ended, and already in effect."""
    candidates = [
        s for s in states.values()
        if s.status in (Status.APPLIED, Status.CONFIRMED)
        and s.command.effective_at <= as_of
    ]
    return max(candidates, key=lambda s: s.applied_at, default=None)


def _compliance(active: CommandState, latest: Reading | None, as_of, settings):
    target = active.command.target_max_power_kw
    if latest is None:
        return Compliance.UNKNOWN, "no meter readings"

    age = (as_of - latest.observed_at).total_seconds()
    if age > settings.max_reading_age_seconds:
        return Compliance.UNKNOWN, (
            f"latest reading is {age:.0f} seconds old "
            f"(limit {settings.max_reading_age_seconds})")
    if latest.observed_at < active.applied_at:
        return Compliance.UNKNOWN, "no reading since the command was applied"

    power = latest.power_kw
    if power <= _limit(active.command, settings):
        return Compliance.COMPLIANT, (
            f"{power:,.0f} kW is within {settings.tolerance_percent:g}% "
            f"of the {target:,.0f} kW target")

    since_applied = (latest.observed_at - active.applied_at).total_seconds()
    if since_applied <= settings.ramp_down_seconds:
        return Compliance.RAMPING_DOWN, (
            f"{power:,.0f} kW is over the {target:,.0f} kW target, "
            f"{since_applied:.0f} seconds after applied "
            f"(allowed {settings.ramp_down_seconds})")
    return Compliance.NOT_COMPLIANT, (
        f"{power:,.0f} kW is over the {target:,.0f} kW target")


# --- Notes for the readings list ---------------------------------------------


def _reading_notes(readings, latest, confirmed_by) -> dict[str, list[str]]:
    notes: dict[str, list[str]] = {}
    for reading in readings:
        reading_notes = []
        if reading.measurement_id in confirmed_by:
            reading_notes.append(f"confirmed {confirmed_by[reading.measurement_id]}")
        if latest is not None and reading.measurement_id == latest.measurement_id:
            reading_notes.append("latest reading")
        if not reading_notes:
            reading_notes.append("not used")
        delay = (reading.received_at - reading.observed_at).total_seconds()
        if delay >= 60:
            reading_notes.append(f"arrived {delay / 60:.0f} min after it was taken")
        notes[reading.measurement_id] = reading_notes
    return notes
