"""Waitlist backfill matcher.

When a slot frees up (cancellation / predicted no-show), rank waitlisted
patients who could realistically take it: same service, clinician match
if they asked for one, slot inside their window, and enough travel time
to actually reach the clinic. Every match and exclusion is explained.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .models import Appointment, WaitlistEntry, parse_datetime

AVG_SPEED_KMH = 25.0       # realistic intra-Lahore average
BUFFER_MINUTES = 30        # get-ready / parking / reception buffer


@dataclass
class BackfillMatch:
    entry_id: str
    patient_name: str
    score: float
    travel_minutes: float
    reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"entry_id": self.entry_id, "patient_name": self.patient_name,
                "score": round(self.score, 2),
                "travel_minutes": round(self.travel_minutes, 1),
                "reasons": self.reasons}


@dataclass
class BackfillResult:
    slot_id: str
    slot_start: str
    service: str
    matches: list[BackfillMatch] = field(default_factory=list)
    excluded: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"slot_id": self.slot_id, "slot_start": self.slot_start,
                "service": self.service,
                "matches": [m.to_dict() for m in self.matches],
                "excluded": self.excluded}


def travel_minutes(distance_km: float) -> float:
    return (distance_km / AVG_SPEED_KMH) * 60.0 + BUFFER_MINUTES


def _norm(text: str) -> str:
    return " ".join(str(text).strip().lower().split())


def match_waitlist(slot: Appointment, entries: list[WaitlistEntry],
                   now: datetime | None = None) -> BackfillResult:
    now = parse_datetime(now) if now is not None else slot.booked_at
    result = BackfillResult(slot.id, slot.start.isoformat(), slot.service)
    minutes_until_slot = (slot.start - now).total_seconds() / 60.0

    for e in entries:
        reasons_excluded: list[str] = []
        if _norm(e.service) != _norm(slot.service):
            reasons_excluded.append(f"service mismatch ({e.service} != {slot.service})")
        if e.clinician and slot.clinician and _norm(e.clinician) != _norm(slot.clinician):
            reasons_excluded.append(f"wants {e.clinician}, slot is with {slot.clinician}")
        if not (e.earliest <= slot.start <= e.latest):
            reasons_excluded.append("slot outside patient's acceptable window")
        travel = travel_minutes(e.distance_km)
        if travel > minutes_until_slot:
            reasons_excluded.append(
                f"needs ~{travel:.0f} min travel+buffer, only "
                f"{minutes_until_slot:.0f} min until slot")
        if reasons_excluded:
            result.excluded.append({"entry_id": e.id, "patient_name": e.patient_name,
                                    "reasons": reasons_excluded})
            continue

        # Transparent ranking score (higher = call first).
        score = 0.0
        reasons: list[str] = []
        priority_points = (6 - e.priority) * 10
        score += priority_points
        reasons.append(f"priority {e.priority}/5 (+{priority_points})")
        if e.waiting_since is not None:
            wait_days = max(0.0, (now - e.waiting_since).total_seconds() / 86400.0)
            wait_points = min(wait_days, 30.0)
            score += wait_points
            reasons.append(f"waiting {wait_days:.0f} days (+{wait_points:.0f})")
        distance_points = max(0.0, 20.0 - e.distance_km)
        score += distance_points
        reasons.append(f"{e.distance_km:.0f} km away (+{distance_points:.0f})")
        if e.flexible:
            score += 10
            reasons.append("marked flexible / can come at short notice (+10)")
        if e.clinician and _norm(e.clinician) == _norm(slot.clinician):
            score += 5
            reasons.append("preferred clinician match (+5)")
        result.matches.append(BackfillMatch(e.id, e.patient_name, score, travel, reasons))

    result.matches.sort(key=lambda m: (-m.score, m.entry_id))
    return result
