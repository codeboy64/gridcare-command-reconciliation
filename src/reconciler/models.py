"""The shapes of the data the tool works with. The logic lives elsewhere.

Sections:
- Statuses and compliance
- The three kinds of message (as read from the file)
- The scenario after loading
- Settings
- What we work out (reconcile.py fills these in)
"""

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum


# --- Statuses and compliance -------------------------------------------------


class Status(StrEnum):
    """Command statuses (section 6)."""

    # The steps, in the order a command moves through them.
    RECEIVED = "received"
    PICKED_UP = "picked_up"
    ACCEPTED = "accepted"
    APPLIED = "applied"
    CONFIRMED = "confirmed"
    # The two ways a command can end.
    REPLACED = "replaced"
    EXPIRED = "expired"


# Position of each step, so we can tell whether an event moves a status
# forward. A status only ever moves to a higher number.
STEP_ORDER = {
    Status.RECEIVED: 0,
    Status.PICKED_UP: 1,
    Status.ACCEPTED: 2,
    Status.APPLIED: 3,
    Status.CONFIRMED: 4,
}

# Which controller event moves a command to which step.
EVENT_TO_STEP = {
    "command_retrieved": Status.PICKED_UP,
    "command_accepted": Status.ACCEPTED,
    "command_applied": Status.APPLIED,
}

# Controller events about the connection, not about a command.
CONNECTION_EVENTS = {"controller_connected", "controller_disconnected"}


class Compliance(StrEnum):
    """Is the site following the active command? (D13)"""

    COMPLIANT = "compliant"
    RAMPING_DOWN = "ramping_down"
    NOT_COMPLIANT = "not_compliant"
    UNKNOWN = "unknown"


# --- The three kinds of message (as read from the file) ----------------------


@dataclass(frozen=True)
class Command:
    """A request from GridCARE to cap the site's power for a while."""

    request_id: str
    idempotency_key: str
    received_at: datetime
    target_max_power_kw: float
    effective_at: datetime
    expires_at: datetime
    replaces_idempotency_key: str | None  # the command this one replaces


@dataclass(frozen=True)
class ControllerEvent:
    """Something the site's controller reports."""

    event_id: str
    event_type: str
    occurred_at: datetime
    received_at: datetime
    command_ref: str | None  # idempotency key; None for connection events


@dataclass(frozen=True)
class Reading:
    """A meter reading of the site's power use."""

    measurement_id: str
    observed_at: datetime
    received_at: datetime
    power_kw: float


# --- The scenario after loading ---------------------------------------------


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


# --- Settings ----------------------------------------------------------------


@dataclass(frozen=True)
class Settings:
    """The adjustable numbers (D2, D3, D4)."""

    tolerance_percent: float = 1.0
    ramp_down_seconds: int = 120
    max_reading_age_seconds: int = 300


# --- What we work out (reconcile.py fills these in) --------------------------


@dataclass
class CommandState:
    """What we know about one command so far."""

    key: str  # the command's idempotency key, e.g. "...:v1"
    command: Command
    status: Status = Status.RECEIVED
    history: list[dict] = field(default_factory=list)
    applied_at: datetime | None = None
    replaced_by: str | None = None

    @property
    def has_ended(self) -> bool:
        return self.status in (Status.REPLACED, Status.EXPIRED)


@dataclass
class Result:
    """Everything the tool found. output.py turns this into JSON."""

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
