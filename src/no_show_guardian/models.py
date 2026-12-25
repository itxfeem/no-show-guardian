"""Data models and validation for No-Show Guardian.

All datetimes are timezone-aware. The default clinic timezone is
Asia/Karachi; naive inputs are interpreted in that timezone (documented
behaviour, not a silent guess for other zones).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from zoneinfo import ZoneInfo

KARACHI = ZoneInfo("Asia/Karachi")

WEATHER_FLAGS = ("clear", "rain", "heat", "storm", "fog", "unknown")
CHANNELS = ("whatsapp", "sms", "call", "email", "in_person")
STATUSES = (
    "scheduled", "reminded", "confirmed", "reschedule_requested",
    "cancelled", "checked_in", "completed", "no_show",
)


def parse_datetime(value: str | datetime) -> datetime:
    """Parse ISO-8601; a trailing 'Z' is accepted. Naive -> Asia/Karachi."""
    if isinstance(value, datetime):
        dt = value
    else:
        text = str(value).strip()
        if not text:
            raise ValueError("datetime value is empty")
        if text.endswith(("Z", "z")):
            text = text[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(text)
        except ValueError as exc:
            raise ValueError(f"invalid ISO-8601 datetime: {value!r}") from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=KARACHI)
    return dt.astimezone(KARACHI)


def _require_non_empty(value: str, name: str) -> str:
    text = str(value).strip()
    if not text:
        raise ValueError(f"{name} must not be empty")
    return text


@dataclass
class Appointment:
    id: str
    patient_name: str
    service: str
    start: datetime
    booked_at: datetime
    clinician: str = ""
    phone: str = ""
    distance_km: float = 0.0
    prior_no_shows: int = 0
    prior_attended: int = 0
    confirmed: bool = False
    is_first_visit: bool = False
    preferred_channel: str = "whatsapp"
    fee_pkr: float = 0.0
    weather_flag: str = "unknown"
    status: str = "scheduled"

    def __post_init__(self) -> None:
        self.id = _require_non_empty(self.id, "id")
        self.patient_name = _require_non_empty(self.patient_name, "patient_name")
        self.service = _require_non_empty(self.service, "service")
        self.start = parse_datetime(self.start)
        self.booked_at = parse_datetime(self.booked_at)
        if self.booked_at > self.start:
            raise ValueError(
                f"appointment {self.id}: booked_at is after start "
                "(negative lead time)"
            )
        self.distance_km = float(self.distance_km)
        self.fee_pkr = float(self.fee_pkr)
        self.prior_no_shows = int(self.prior_no_shows)
        self.prior_attended = int(self.prior_attended)
        if self.distance_km < 0:
            raise ValueError(f"appointment {self.id}: distance_km must be >= 0")
        if self.fee_pkr < 0:
            raise ValueError(f"appointment {self.id}: fee_pkr must be >= 0")
        if self.prior_no_shows < 0 or self.prior_attended < 0:
            raise ValueError(f"appointment {self.id}: history counts must be >= 0")
        self.weather_flag = str(self.weather_flag).strip().lower() or "unknown"
        if self.weather_flag not in WEATHER_FLAGS:
            raise ValueError(
                f"appointment {self.id}: weather_flag must be one of {WEATHER_FLAGS}"
            )
        self.preferred_channel = str(self.preferred_channel).strip().lower() or "whatsapp"
        if self.preferred_channel not in CHANNELS:
            raise ValueError(
                f"appointment {self.id}: preferred_channel must be one of {CHANNELS}"
            )
        self.status = str(self.status).strip().lower() or "scheduled"
        if self.status not in STATUSES:
            raise ValueError(f"appointment {self.id}: status must be one of {STATUSES}")
        self.confirmed = bool(self.confirmed)
        self.is_first_visit = bool(self.is_first_visit)

    @property
    def lead_time_days(self) -> float:
        return (self.start - self.booked_at).total_seconds() / 86400.0

    @property
    def prior_total(self) -> int:
        return self.prior_no_shows + self.prior_attended

    @property
    def prior_no_show_rate(self) -> float | None:
        if self.prior_total == 0:
            return None
        return self.prior_no_shows / self.prior_total

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "patient_name": self.patient_name,
            "phone": self.phone,
            "service": self.service,
            "clinician": self.clinician,
            "start": self.start.isoformat(),
            "booked_at": self.booked_at.isoformat(),
            "distance_km": self.distance_km,
            "prior_no_shows": self.prior_no_shows,
            "prior_attended": self.prior_attended,
            "confirmed": self.confirmed,
            "is_first_visit": self.is_first_visit,
            "preferred_channel": self.preferred_channel,
            "fee_pkr": self.fee_pkr,
            "weather_flag": self.weather_flag,
            "status": self.status,
        }


@dataclass
class WaitlistEntry:
    id: str
    patient_name: str
    service: str
    earliest: datetime
    latest: datetime
    clinician: str = ""
    phone: str = ""
    distance_km: float = 0.0
    priority: int = 3  # 1 = urgent .. 5 = low
    waiting_since: datetime | None = None
    flexible: bool = False
    fee_pkr: float = 0.0

    def __post_init__(self) -> None:
        self.id = _require_non_empty(self.id, "id")
        self.patient_name = _require_non_empty(self.patient_name, "patient_name")
        self.service = _require_non_empty(self.service, "service")
        self.earliest = parse_datetime(self.earliest)
        self.latest = parse_datetime(self.latest)
        if self.latest < self.earliest:
            raise ValueError(f"waitlist {self.id}: latest is before earliest")
        if self.waiting_since is not None:
            self.waiting_since = parse_datetime(self.waiting_since)
        self.distance_km = float(self.distance_km)
        self.fee_pkr = float(self.fee_pkr)
        self.priority = int(self.priority)
        if self.distance_km < 0 or self.fee_pkr < 0:
            raise ValueError(f"waitlist {self.id}: distance_km/fee_pkr must be >= 0")
        if not 1 <= self.priority <= 5:
            raise ValueError(f"waitlist {self.id}: priority must be 1..5")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "patient_name": self.patient_name,
            "phone": self.phone,
            "service": self.service,
            "clinician": self.clinician,
            "earliest": self.earliest.isoformat(),
            "latest": self.latest.isoformat(),
            "distance_km": self.distance_km,
            "priority": self.priority,
            "waiting_since": self.waiting_since.isoformat() if self.waiting_since else "",
            "flexible": self.flexible,
            "fee_pkr": self.fee_pkr,
        }
