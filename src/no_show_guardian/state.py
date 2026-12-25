"""Confirmation-tracking state machine.

    scheduled -> reminded -> confirmed -> checked_in -> completed
        |           |            |             |
        +-----------+------------+-------------+--> cancelled / no_show
                    +-> reschedule_requested -> scheduled (new slot)

Invalid jumps (e.g. completed -> confirmed) raise ``InvalidTransition``
instead of silently corrupting a clinic's day sheet.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from .models import KARACHI, STATUSES, parse_datetime

TRANSITIONS: dict[str, frozenset[str]] = {
    "scheduled": frozenset({"reminded", "confirmed", "reschedule_requested", "cancelled"}),
    "reminded": frozenset({"reminded", "confirmed", "reschedule_requested",
                           "cancelled", "no_show"}),
    "confirmed": frozenset({"reminded", "reschedule_requested", "cancelled",
                            "checked_in", "no_show"}),
    "reschedule_requested": frozenset({"scheduled", "cancelled"}),
    "checked_in": frozenset({"completed", "cancelled"}),
    "cancelled": frozenset(),
    "completed": frozenset(),
    "no_show": frozenset({"scheduled"}),  # rebooked after a no-show
}

TERMINAL = frozenset({"cancelled", "completed"})


class InvalidTransition(ValueError):
    pass


def can_transition(current: str, target: str) -> bool:
    if current not in TRANSITIONS or target not in STATUSES:
        return False
    return target in TRANSITIONS[current]


@dataclass
class Transition:
    from_state: str
    to_state: str
    at: datetime
    note: str = ""

    def to_dict(self) -> dict:
        return {"from": self.from_state, "to": self.to_state,
                "at": self.at.isoformat(), "note": self.note}


@dataclass
class ConfirmationTracker:
    appointment_id: str
    state: str = "scheduled"
    history: list[Transition] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.state not in STATUSES:
            raise ValueError(f"state must be one of {STATUSES}")

    @property
    def is_terminal(self) -> bool:
        return self.state in TERMINAL

    @property
    def is_confirmed(self) -> bool:
        return self.state in ("confirmed", "checked_in", "completed")

    def transition(self, target: str, at: datetime | None = None,
                   note: str = "") -> Transition:
        target = str(target).strip().lower()
        if target not in STATUSES:
            raise InvalidTransition(f"unknown state: {target!r}")
        if not can_transition(self.state, target):
            allowed = ", ".join(sorted(TRANSITIONS[self.state])) or "none (terminal)"
            raise InvalidTransition(
                f"{self.appointment_id}: cannot go {self.state} -> {target}; "
                f"allowed: {allowed}"
            )
        when = parse_datetime(at) if at is not None else datetime.now(KARACHI)
        entry = Transition(self.state, target, when, note)
        self.history.append(entry)
        self.state = target
        return entry

    # Friendly verbs used by front-desk staff.
    def mark_reminded(self, **kw): return self.transition("reminded", **kw)
    def confirm(self, **kw): return self.transition("confirmed", **kw)
    def request_reschedule(self, **kw): return self.transition("reschedule_requested", **kw)
    def cancel(self, **kw): return self.transition("cancelled", **kw)
    def check_in(self, **kw): return self.transition("checked_in", **kw)
    def complete(self, **kw): return self.transition("completed", **kw)
    def mark_no_show(self, **kw): return self.transition("no_show", **kw)

    def to_dict(self) -> dict:
        return {"appointment_id": self.appointment_id, "state": self.state,
                "history": [h.to_dict() for h in self.history]}
