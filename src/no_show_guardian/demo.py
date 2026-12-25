"""Deterministic synthetic demo data (no real patients, no real numbers)."""
from __future__ import annotations

import random
from datetime import datetime, timedelta

from .models import KARACHI, Appointment, WaitlistEntry, parse_datetime

FIRST_NAMES = ["Ahmed", "Fatima", "Ali", "Ayesha", "Bilal", "Hira", "Usman",
               "Mahnoor", "Hamza", "Zainab", "Omar", "Iqra", "Hassan", "Noor",
               "Shahid", "Amna", "Talha", "Maryam", "Arslan", "Sana"]
LAST_NAMES = ["Khan", "Malik", "Ahmed", "Raza", "Iqbal", "Shah", "Butt",
              "Chaudhry", "Aslam", "Tariq"]
SERVICES = [
    ("General consultation", "Dr. Sara Malik", 2500),
    ("Dental checkup", "Dr. Omar Farooq", 3000),
    ("Physiotherapy session", "Dr. Hina Aslam", 3500),
    ("Dermatology review", "Dr. Sara Malik", 4000),
    ("Eye examination", "Dr. Bilal Tariq", 2800),
    ("Child health check", "Dr. Amina Raza", 2200),
]
WEATHER = ["clear", "clear", "clear", "unknown", "rain", "heat", "fog"]


def generate_demo(count: int = 24, seed: int = 42,
                  base: datetime | None = None) -> tuple[list[Appointment], list[WaitlistEntry]]:
    if count < 1:
        raise ValueError("count must be >= 1")
    rng = random.Random(seed)
    base = parse_datetime(base) if base is not None else datetime.now(KARACHI).replace(
        hour=9, minute=0, second=0, microsecond=0)
    appointments: list[Appointment] = []
    for i in range(count):
        service, clinician, fee = SERVICES[rng.randrange(len(SERVICES))]
        start = base + timedelta(days=rng.randint(1, 10),
                                 hours=rng.choice([0, 1, 2, 4, 6, 8, 10]),
                                 minutes=rng.choice([0, 30]))
        booked = start - timedelta(days=rng.choice([0, 1, 3, 6, 10, 18, 35]),
                                   hours=rng.randint(0, 10))
        attended = rng.choice([0, 0, 1, 2, 4, 6])
        appointments.append(Appointment(
            id=f"APT-{i + 1:03d}",
            patient_name=f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}",
            phone=f"0300-000{i + 1:04d}",  # clearly synthetic demo numbers
            service=service, clinician=clinician,
            start=start, booked_at=min(booked, start - timedelta(hours=1)),
            distance_km=round(rng.choice([1.2, 3.5, 6.0, 9.5, 14.0, 24.0]), 1),
            prior_no_shows=rng.choice([0, 0, 0, 1, 2, 3]) if attended else rng.choice([0, 1]),
            prior_attended=attended,
            confirmed=rng.random() < 0.45,
            is_first_visit=attended == 0 and rng.random() < 0.6,
            preferred_channel=rng.choice(["whatsapp", "whatsapp", "sms", "call"]),
            fee_pkr=fee + rng.choice([0, 0, 500]),
            weather_flag=rng.choice(WEATHER),
        ))
    appointments.sort(key=lambda a: a.start)

    waitlist: list[WaitlistEntry] = []
    for j in range(max(4, count // 3)):
        service, clinician, fee = SERVICES[rng.randrange(len(SERVICES))]
        waitlist.append(WaitlistEntry(
            id=f"WL-{j + 1:03d}",
            patient_name=f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}",
            phone=f"0301-000{j + 1:04d}",
            service=service,
            clinician=clinician if rng.random() < 0.5 else "",
            earliest=base, latest=base + timedelta(days=12),
            distance_km=round(rng.choice([1.5, 4.0, 8.0, 15.0]), 1),
            priority=rng.randint(1, 5),
            waiting_since=base - timedelta(days=rng.randint(1, 20)),
            flexible=rng.random() < 0.5,
            fee_pkr=fee,
        ))
    return appointments, waitlist
