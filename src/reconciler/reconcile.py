"""The core logic: work out what's going on at the site.

What it does, in order (steps 3 to 10 of section 8 in DESIGN.md):
3. Removes duplicates (D7).
4. Puts controller events and meter readings into one timeline, ordered by
   when they happened, not when they arrived (D6).
5-7. Walks through the timeline once. Controller events move a command's
   status forward (never back). When a replacement is applied, the old
   command becomes "replaced" (D5). A reading taken after "applied" and
   within the limit makes the command "confirmed" (D1, D2).
8. Marks commands past their end time as "expired" (D10).
9. Picks the active command (D12).
10. Works out compliance for the active command (D2, D3, D4, D13).

output.py turns the result into JSON.
"""

from datetime import datetime

from .models import (
    CONNECTION_EVENTS,
    EVENT_TO_STEP,
    STEP_ORDER,
    Command,
    CommandState,
    Compliance,
    ControllerEvent,
    Reading,
    Result,
    Scenario,
    Settings,
    Status,
)

# A message that arrives this many seconds or more after it happened is late.
# Late messages that change a status get a note in the history.
LATE_AFTER_SECONDS = 60


def reconcile(scenario: Scenario, settings: Settings = Settings()) -> Result:
    skipped: list[dict] = []   # duplicates, with the reason
    warnings: list[str] = []   # anything odd the operator should know about

    # Step 3: remove duplicates (D7).
    commands = drop_duplicate_commands(scenario.commands, skipped, warnings)
    events = drop_duplicate_events(scenario.events, skipped)
    readings = drop_duplicate_readings(scenario.readings, skipped)

    # One CommandState per command, each starting at "received".
    states: dict[str, CommandState] = {}  # key -> tracking card
    for command in commands:
        state = CommandState(key=command.idempotency_key, command=command)
        state.history.append({"at": command.received_at,
                              "status": Status.RECEIVED,
                              "source": command.request_id})
        states[state.key] = state

    # Warn if a command replaces one we never received (something may be lost).
    for state in states.values():
        old_key = state.command.replaces_idempotency_key
        if old_key is not None and old_key not in states:
            warnings.append(f"{state.key} replaces {old_key}, which was never received")

    # Step 4: one timeline of events and readings, in the order they happened.
    timeline = sorted(events + readings, key=when_it_happened)

    # Steps 5 to 7: walk through the timeline once.
    controller_online = None
    controller_history = []
    confirmed_by = {}  # measurement_id -> key of the command it confirmed

    for item in timeline:
        if isinstance(item, Reading):
            # A reading may confirm an applied command.
            check_confirmation(item, states, settings, confirmed_by)
        elif item.event_type in CONNECTION_EVENTS:
            # Connected/disconnected: track whether the controller is online (D8).
            controller_online = item.event_type == "controller_connected"
            controller_history.append({
                "at": item.occurred_at,
                "event": "connected" if controller_online else "disconnected",
                "source": item.event_id,
            })
        else:
            # Picked up / accepted / applied: move that command's status forward.
            apply_command_event(item, states, warnings)

    # Step 8: commands past their end time are expired (D10).
    for state in states.values():
        if not state.has_ended and scenario.as_of >= state.command.expires_at:
            state.status = Status.EXPIRED
            state.history.append({"at": state.command.expires_at,
                                  "status": Status.EXPIRED,
                                  "source": "expires_at"})

    # Step 9: the active command (D12).
    active = pick_active(states, scenario.as_of)
    # Is a change coming? A command that replaces the active one but isn't
    # applied yet (D5). E.g. at 14:13: active = v1 (now), pending = v2 (next).
    replacement_pending = None
    if active is not None:
        for state in states.values():
            if state.command.replaces_idempotency_key == active.key and not state.has_ended:
                replacement_pending = state.key

    # Step 10: compliance for the active command (D13).
    # Latest by when it was taken, not when it arrived (D6).
    latest = max(readings, key=lambda r: r.observed_at, default=None)
    compliance, compliance_reason = None, None
    if active is not None:
        compliance, compliance_reason = check_compliance(active, latest, scenario.as_of, settings)

    # Entries can be added out of order (e.g. "replaced" comes from another
    # command's event), so sort each history by time before returning.
    for state in states.values():
        state.history.sort(key=lambda entry: entry["at"])

    return Result(
        scenario=scenario,
        settings=settings,
        commands=sorted(states.values(), key=lambda s: s.command.received_at),
        controller_online=controller_online,
        controller_history=controller_history,
        readings=sorted(readings, key=lambda r: r.observed_at),
        reading_notes=notes_for_readings(readings, latest, confirmed_by),
        active=active,
        replacement_pending=replacement_pending,
        latest_reading=latest,
        compliance=compliance,
        compliance_reason=compliance_reason,
        skipped=skipped,
        warnings=warnings,
    )


# --- Step 3: duplicates (D7) -----------------------------------------------


def drop_duplicate_commands(commands: list[Command], skipped: list[dict],
                            warnings: list[str]) -> list[Command]:
    """Same key + same content = one command. Same key + different = keep first, warn."""
    kept = {}
    # Sort by arrival so "first" means first to arrive, not first in the file.
    for command in sorted(commands, key=lambda c: (c.received_at, c.request_id)):
        first = kept.get(command.idempotency_key)
        if first is None:
            kept[command.idempotency_key] = command
        elif same_content(first, command):
            skipped.append({"source": command.request_id,
                            "reason": f"duplicate of {first.request_id} (same key, same content)"})
        else:
            skipped.append({"source": command.request_id,
                            "reason": f"conflicts with {first.request_id} (same key, "
                                      f"different content); kept {first.request_id}"})
            warnings.append(f"{command.request_id} has the same key as {first.request_id} "
                            f"but different content; kept {first.request_id}")
    return list(kept.values())


def same_content(a: Command, b: Command) -> bool:
    """Compare what the command asks for; request_id and received_at always differ."""
    return (a.target_max_power_kw == b.target_max_power_kw
            and a.effective_at == b.effective_at
            and a.expires_at == b.expires_at
            and a.replaces_idempotency_key == b.replaces_idempotency_key)


def drop_duplicate_events(events: list[ControllerEvent],
                          skipped: list[dict]) -> list[ControllerEvent]:
    """Keep the first copy of each event ID to arrive."""
    kept = {}
    # Sort by arrival so "first" means first to arrive, not first in the file.
    for event in sorted(events, key=lambda e: (e.received_at, e.event_id)):
        if event.event_id in kept:
            skipped.append({"source": event.event_id,
                            "reason": f"duplicate event ID (second copy, received "
                                      f"{event.received_at:%H:%M:%S})"})
        else:
            kept[event.event_id] = event
    return list(kept.values())


def drop_duplicate_readings(readings: list[Reading],
                            skipped: list[dict]) -> list[Reading]:
    """Keep the first copy of each measurement ID to arrive."""
    kept = {}
    # Sort by arrival so "first" means first to arrive, not first in the file.
    for reading in sorted(readings, key=lambda r: (r.received_at, r.measurement_id)):
        if reading.measurement_id in kept:
            skipped.append({"source": reading.measurement_id,
                            "reason": f"duplicate measurement ID (second copy, received "
                                      f"{reading.received_at:%H:%M:%S})"})
        else:
            kept[reading.measurement_id] = reading
    return list(kept.values())


# --- Step 4: ordering (D6) --------------------------------------------------


def when_it_happened(item: ControllerEvent | Reading) -> tuple:
    """Sort key: time it happened, then events before readings, then ID.

    The last two only break ties, so the order never depends on how the
    input file was arranged.
    """
    if isinstance(item, Reading):
        return (item.observed_at, 1, item.measurement_id)
    return (item.occurred_at, 0, item.event_id)


# --- Steps 5 and 6: controller events (section 5, D5, D11) -----------------


def apply_command_event(event: ControllerEvent, states: dict[str, CommandState],
                        warnings: list[str]) -> None:
    """Move the command's status forward, or note that the event changed nothing."""
    state = states.get(event.command_ref)
    if state is None:
        warnings.append(f"{event.event_id} refers to {event.command_ref}, which was never received")
        return

    step = EVENT_TO_STEP[event.event_type]   # e.g. command_applied -> applied
    arrived_after = int((event.received_at - event.occurred_at).total_seconds())  # delay

    # The forward-only rule: if the command has ended, or is already at this
    # step or past it, the event changes nothing and only goes in the history.
    if state.has_ended or STEP_ORDER[step] <= STEP_ORDER[state.status]:
        state.history.append({
            "at": event.occurred_at,
            "source": event.event_id,
            "note": f"{event.event_type}, no change: already {state.status}",
            "arrived_after_seconds": arrived_after,
        })
        return

    # Otherwise the status moves forward. If the event arrived a minute or
    # more late, say so, so delays can be spotted.
    state.status = step
    entry = {"at": event.occurred_at, "status": step, "source": event.event_id}
    if arrived_after >= LATE_AFTER_SECONDS:
        entry["arrived_after_seconds"] = arrived_after
    state.history.append(entry)

    # Applying a replacement retires the command it replaces (D5).
    if step == Status.APPLIED:
        state.applied_at = event.occurred_at
        replace_old_command(state, event, states)


def replace_old_command(new_state: CommandState, event: ControllerEvent,
                        states: dict[str, CommandState]) -> None:
    """When a replacement is applied, the command it replaces becomes replaced (D5)."""
    old_state = states.get(new_state.command.replaces_idempotency_key)
    if old_state is None or old_state.has_ended:
        return  # replaces nothing, or the old one already ended
    old_state.status = Status.REPLACED
    old_state.replaced_by = new_state.key
    old_state.history.append({
        "at": event.occurred_at,
        "status": Status.REPLACED,
        "source": event.event_id,
        "note": f"replaced by {new_state.key}",
    })


# --- Step 7: confirmation (D1, D2) -----------------------------------------


def check_confirmation(reading: Reading, states: dict[str, CommandState],
                       settings: Settings, confirmed_by: dict[str, str]) -> None:
    """A reading taken after "applied" and within the limit confirms the command."""
    for state in states.values():
        if state.status != Status.APPLIED:
            continue  # only an applied command can become confirmed
        if reading.observed_at < state.applied_at:
            continue  # meter reading was taken before the command was applied
        if reading.power_kw <= power_limit(state.command, settings):
            state.status = Status.CONFIRMED
            entry = {
                "at": reading.observed_at,
                "status": Status.CONFIRMED,
                "source": reading.measurement_id,
                "note": f"{reading.power_kw:,.0f} kW",
            }
            arrived_after = int((reading.received_at - reading.observed_at).total_seconds())
            if arrived_after >= LATE_AFTER_SECONDS:
                entry["arrived_after_seconds"] = arrived_after  # a late reading
            state.history.append(entry)
            confirmed_by[reading.measurement_id] = state.key


def power_limit(command: Command, settings: Settings) -> float:
    """The target plus the buffer, e.g. 8,000 kW + 1% = 8,080 kW (D2)."""
    return command.target_max_power_kw * (1 + settings.tolerance_percent / 100)


# --- Steps 9 and 10: active command and compliance (D12, D13) --------------


def pick_active(states: dict[str, CommandState], as_of: datetime) -> CommandState | None:
    """The applied or confirmed command that's already in effect."""
    active = None
    for state in states.values():
        # 1. Must be applied (skips ones still on their way, or ended).
        if state.status not in (Status.APPLIED, Status.CONFIRMED):
            continue
        # 2. Its start time must have arrived by as_of.
        if state.command.effective_at > as_of:
            continue
        # 3. If two overlap (rare), take the most recently applied.
        if active is None or state.applied_at > active.applied_at:
            active = state
    return active


def check_compliance(active: CommandState, latest: Reading | None, as_of: datetime,
                     settings: Settings) -> tuple[Compliance, str]:
    """Returns (compliance, reason) for the active command."""
    target = active.command.target_max_power_kw

    # Checked in order: first the reasons we can't tell, then the real answers.
    if latest is None:
        return Compliance.UNKNOWN, "no meter readings"
    age = (as_of - latest.observed_at).total_seconds()  # D4
    if age > settings.max_reading_age_seconds:
        return Compliance.UNKNOWN, (f"latest reading is {age:.0f} seconds old "
                                    f"(limit {settings.max_reading_age_seconds})")
    if latest.observed_at < active.applied_at:  # reading is about the old limit
        return Compliance.UNKNOWN, "no reading since the command was applied"

    power = latest.power_kw
    if power <= power_limit(active.command, settings):  # D2
        return Compliance.COMPLIANT, (f"{power:,.0f} kW is within {settings.tolerance_percent:g}% "
                                      f"of the {target:,.0f} kW target")

    since_applied = (latest.observed_at - active.applied_at).total_seconds()
    if since_applied <= settings.ramp_down_seconds:  # still slowing down (D3)
        return Compliance.RAMPING_DOWN, (f"{power:,.0f} kW is over the {target:,.0f} kW target, "
                                         f"{since_applied:.0f} seconds after applied "
                                         f"(allowed {settings.ramp_down_seconds})")
    return Compliance.NOT_COMPLIANT, f"{power:,.0f} kW is over the {target:,.0f} kW target"


# --- Notes for the readings list in the output --------------------------------


def notes_for_readings(readings: list[Reading], latest: Reading | None,
                       confirmed_by: dict[str, str]) -> dict[str, list[str]]:
    """A short note per reading saying how it was used."""
    notes = {}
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
