"""The shapes of the data the tool works with."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class Status(StrEnum):
    """Command statuses (section 7)."""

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


@dataclass(frozen=True)
class Settings:
    """The adjustable numbers (D2, D3, D4)."""

    tolerance_percent: float = 1.0
    ramp_down_seconds: int = 120
    max_reading_age_seconds: int = 300
