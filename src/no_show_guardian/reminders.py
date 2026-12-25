"""Reminder planner: T-72h / T-24h / T-2h sequences.

- Risk-based intensity: low = T-24h only; medium = T-24h + T-2h;
  high/critical = full T-72h + T-24h + T-2h. ``strategy="full"`` forces all.
- Quiet hours 22:00-08:00 Asia/Karachi: a reminder landing in quiet hours
  moves to 08:00, unless that would be at/after the appointment, in which
  case it moves back to 21:00 the previous evening. Patients should not
  get a 3 a.m. WhatsApp from their clinic.
- Templates in English and Roman Urdu (the way many Lahore patients
  actually read messages). This module only *plans* messages; sending is
  left to whatever channel the clinic already uses.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from .models import KARACHI, Appointment, parse_datetime
from .risk import RiskAssessment, assess

QUIET_START_HOUR = 22
QUIET_END_HOUR = 8
OFFSETS = (("T-72h", timedelta(hours=72)), ("T-24h", timedelta(hours=24)),
           ("T-2h", timedelta(hours=2)))
LANGUAGES = ("en", "ur-roman")

TEMPLATES = {
    "en": {
        "T-72h": ("Assalam-o-Alaikum {name}, this is a reminder of your "
                  "{service} appointment on {date} at {time}{clinician_part}. "
                  "Please reply YES to confirm, or let us know if you need to reschedule."),
        "T-24h": ("Assalam-o-Alaikum {name}, your {service} appointment is "
                  "tomorrow, {date} at {time}{clinician_part}. "
                  "Please reply YES to confirm."),
        "T-2h": ("Assalam-o-Alaikum {name}, your {service} appointment is "
                 "today at {time}{clinician_part}. Please arrive 10 minutes early."),
    },
    "ur-roman": {
        "T-72h": ("Assalam-o-Alaikum {name}, yeh aap ki {service} appointment "
                  "ki yaad-dehani hai: {date} ko {time} bajay{clinician_part}. "
                  "Confirm karne ke liye YES likh kar reply karein, ya reschedule "
                  "karna ho to bata dein."),
        "T-24h": ("Assalam-o-Alaikum {name}, kal {date} ko {time} bajay aap ki "
                  "{service} appointment hai{clinician_part}. "
                  "Confirm karne ke liye YES reply karein."),
        "T-2h": ("Assalam-o-Alaikum {name}, aaj {time} bajay aap ki {service} "
                 "appointment hai{clinician_part}. Barah-e-karam 10 minute pehle "
                 "pohanch jayein."),
    },
}


@dataclass
class Reminder:
    appointment_id: str
    patient_name: str
    offset_label: str
    scheduled_at: datetime
    channel: str
    language: str
    message: str
    risk_band: str
    quiet_hours_adjusted: bool = False

    def to_dict(self) -> dict:
        return {
            "appointment_id": self.appointment_id,
            "patient_name": self.patient_name,
            "offset": self.offset_label,
            "scheduled_at": self.scheduled_at.isoformat(),
            "channel": self.channel,
            "language": self.language,
            "risk_band": self.risk_band,
            "quiet_hours_adjusted": self.quiet_hours_adjusted,
            "message": self.message,
        }


def apply_quiet_hours(when: datetime, appointment_start: datetime) -> tuple[datetime, bool]:
    """Shift ``when`` out of 22:00-08:00. Returns (new_time, was_adjusted)."""
    when = when.astimezone(KARACHI)
    if QUIET_END_HOUR <= when.hour < QUIET_START_HOUR:
        return when, False
    if when.hour >= QUIET_START_HOUR:
        candidate = (when + timedelta(days=1)).replace(
            hour=QUIET_END_HOUR, minute=0, second=0, microsecond=0)
    else:  # early morning, before 08:00
        candidate = when.replace(hour=QUIET_END_HOUR, minute=0, second=0, microsecond=0)
    if candidate < appointment_start:
        return candidate, True
    # 08:00 would be too late: send the previous evening at 21:00 instead.
    evening = when.replace(hour=21, minute=0, second=0, microsecond=0)
    if when.hour < QUIET_END_HOUR:
        evening -= timedelta(days=1)
    return evening, True


def _offsets_for(band: str, strategy: str) -> tuple[tuple[str, timedelta], ...]:
    if strategy == "full":
        return OFFSETS
    if strategy != "risk_based":
        raise ValueError("strategy must be 'risk_based' or 'full'")
    if band == "low":
        return OFFSETS[1:2]          # T-24h
    if band == "medium":
        return OFFSETS[1:]           # T-24h, T-2h
    return OFFSETS                   # high / critical: all three


def _channel_for(appointment: Appointment, band: str, label: str) -> str:
    # A human call is the strongest nudge; reserve it for the riskiest slot.
    if label == "T-2h" and band == "critical":
        return "call"
    if band in ("high", "critical"):
        return "whatsapp"
    return appointment.preferred_channel


def render_message(appointment: Appointment, label: str, language: str) -> str:
    if language not in TEMPLATES:
        raise ValueError(f"language must be one of {LANGUAGES}")
    clinician_part = f" with {appointment.clinician}" if appointment.clinician else ""
    if language == "ur-roman" and appointment.clinician:
        clinician_part = f" ({appointment.clinician} ke saath)"
    return TEMPLATES[language][label].format(
        name=appointment.patient_name,
        service=appointment.service,
        date=appointment.start.strftime("%A %d %B %Y"),
        time=appointment.start.strftime("%I:%M %p").lstrip("0"),
        clinician_part=clinician_part,
    )


def plan_reminders(
    appointment: Appointment,
    now: datetime | None = None,
    language: str = "en",
    strategy: str = "risk_based",
    assessment: RiskAssessment | None = None,
) -> list[Reminder]:
    """Plan future reminders for one appointment (past ones are skipped)."""
    if language not in LANGUAGES:
        raise ValueError(f"language must be one of {LANGUAGES}")
    now = parse_datetime(now) if now is not None else datetime.now(KARACHI)
    if appointment.status in ("cancelled", "completed", "no_show", "checked_in"):
        return []
    risk = assessment or assess(appointment)
    reminders: list[Reminder] = []
    for label, offset in _offsets_for(risk.band, strategy):
        raw_when = appointment.start - offset
        when, adjusted = apply_quiet_hours(raw_when, appointment.start)
        if when <= now:
            continue  # already in the past; do not plan a late blast
        reminders.append(Reminder(
            appointment_id=appointment.id,
            patient_name=appointment.patient_name,
            offset_label=label,
            scheduled_at=when,
            channel=_channel_for(appointment, risk.band, label),
            language=language,
            message=render_message(appointment, label, language),
            risk_band=risk.band,
            quiet_hours_adjusted=adjusted,
        ))
    return sorted(reminders, key=lambda r: r.scheduled_at)


def plan_all(appointments, now=None, language="en", strategy="risk_based") -> list[Reminder]:
    out: list[Reminder] = []
    for appt in appointments:
        out.extend(plan_reminders(appt, now=now, language=language, strategy=strategy))
    return sorted(out, key=lambda r: (r.scheduled_at, r.appointment_id))
