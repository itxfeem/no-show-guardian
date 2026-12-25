"""Transparent, rule-based no-show risk scoring.

Every point is explained. This is deliberately NOT a black-box ML model:
a clinic manager can read exactly why a patient scored 68, disagree with
a rule, and change the weight in one place (``WEIGHTS`` below).

Research context (see README): appointment reminders are associated with
roughly 22-41% fewer no-shows across published studies; the score exists
to decide *who needs which reminder intensity*, not to label patients.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .models import Appointment

BASE_SCORE = 18
MIN_SCORE, MAX_SCORE = 1, 95

# (threshold, points) tables are kept explicit for auditability.
WEATHER_POINTS = {"clear": -2, "unknown": 0, "fog": 6, "heat": 8, "rain": 12, "storm": 18}


@dataclass
class Contribution:
    factor: str
    points: int
    explanation: str

    def to_dict(self) -> dict:
        return {"factor": self.factor, "points": self.points,
                "explanation": self.explanation}


@dataclass
class RiskAssessment:
    appointment_id: str
    patient_name: str
    service: str
    start: str
    score: int
    band: str
    contributions: list[Contribution] = field(default_factory=list)

    @property
    def probability(self) -> float:
        return self.score / 100.0

    def to_dict(self) -> dict:
        return {
            "appointment_id": self.appointment_id,
            "patient_name": self.patient_name,
            "service": self.service,
            "start": self.start,
            "score": self.score,
            "band": self.band,
            "probability": round(self.probability, 4),
            "contributions": [c.to_dict() for c in self.contributions],
        }


def band_for(score: int) -> str:
    if score < 25:
        return "low"
    if score < 50:
        return "medium"
    if score < 75:
        return "high"
    return "critical"


def assess(appointment: Appointment) -> RiskAssessment:
    a = appointment
    parts: list[Contribution] = [Contribution("base", BASE_SCORE, "Baseline no-show risk")]

    # Lead time: booked long ago -> forgotten / plans changed.
    lead = a.lead_time_days
    if lead > 30:
        parts.append(Contribution("lead_time", 18, f"Booked {lead:.0f} days ahead (>30)"))
    elif lead > 14:
        parts.append(Contribution("lead_time", 12, f"Booked {lead:.0f} days ahead (>14)"))
    elif lead > 7:
        parts.append(Contribution("lead_time", 7, f"Booked {lead:.0f} days ahead (>7)"))
    elif lead < 1:
        parts.append(Contribution("lead_time", -6, "Booked within 24h of the slot"))
    elif lead < 3:
        parts.append(Contribution("lead_time", -3, "Booked 1-3 days ahead"))

    # History: strongest single signal in the literature.
    rate = a.prior_no_show_rate
    if rate is None:
        parts.append(Contribution("history", 5, "No attendance history on record"))
    elif rate > 0.5:
        parts.append(Contribution("history", 26,
            f"Missed {a.prior_no_shows} of {a.prior_total} past appointments (>50%)"))
    elif rate > 0.25:
        parts.append(Contribution("history", 16,
            f"Missed {a.prior_no_shows} of {a.prior_total} past appointments (>25%)"))
    elif rate > 0:
        parts.append(Contribution("history", 8,
            f"Missed {a.prior_no_shows} of {a.prior_total} past appointments"))
    elif a.prior_attended >= 3:
        parts.append(Contribution("history", -10,
            f"Attended all {a.prior_attended} past appointments"))
    else:
        parts.append(Contribution("history", -4, "Clean but short attendance history"))

    # Distance / travel friction (Lahore traffic makes this real).
    d = a.distance_km
    if d > 20:
        parts.append(Contribution("distance", 15, f"{d:.0f} km away (>20 km)"))
    elif d > 10:
        parts.append(Contribution("distance", 9, f"{d:.0f} km away (>10 km)"))
    elif d > 5:
        parts.append(Contribution("distance", 4, f"{d:.0f} km away (>5 km)"))
    elif d <= 2:
        parts.append(Contribution("distance", -3, f"Only {d:.1f} km away"))

    # Confirmation status.
    if a.confirmed or a.status == "confirmed":
        parts.append(Contribution("confirmation", -15, "Patient has confirmed"))
    else:
        parts.append(Contribution("confirmation", 10, "Not yet confirmed"))

    # First visit: no relationship / no sunk familiarity.
    if a.is_first_visit:
        parts.append(Contribution("first_visit", 8, "First visit to this clinic"))

    # Day / time patterns.
    weekday, hour = a.start.weekday(), a.start.hour
    if weekday == 0 and hour < 12:
        parts.append(Contribution("day_time", 5, "Monday morning slot"))
    if weekday == 4 and hour >= 15:
        parts.append(Contribution("day_time", 5, "Friday afternoon slot"))
    if weekday >= 5:
        parts.append(Contribution("day_time", 4, "Weekend slot"))
    if hour < 9:
        parts.append(Contribution("day_time", 6, f"Early slot ({hour:02d}:00)"))
    elif hour >= 19:
        parts.append(Contribution("day_time", 4, f"Late-evening slot ({hour:02d}:00)"))

    # Weather flag (supplied by staff/forecast import; no paid API needed).
    pts = WEATHER_POINTS[a.weather_flag]
    if pts:
        parts.append(Contribution("weather", pts, f"Weather flag: {a.weather_flag}"))

    raw = sum(c.points for c in parts)
    score = max(MIN_SCORE, min(MAX_SCORE, raw))
    if score != raw:
        parts.append(Contribution("clamp", score - raw,
                                  f"Clamped to {MIN_SCORE}-{MAX_SCORE} range"))
    return RiskAssessment(
        appointment_id=a.id, patient_name=a.patient_name, service=a.service,
        start=a.start.isoformat(), score=score, band=band_for(score),
        contributions=parts,
    )


def assess_all(appointments: list[Appointment]) -> list[RiskAssessment]:
    """Assess and return sorted highest-risk first."""
    return sorted((assess(a) for a in appointments),
                  key=lambda r: (-r.score, r.start, r.appointment_id))
