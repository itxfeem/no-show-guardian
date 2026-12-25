"""CSV/JSON import & export with row-level validation errors."""
from __future__ import annotations

import csv
import io
import json
from pathlib import Path

from .models import Appointment, WaitlistEntry

APPOINTMENT_FIELDS = [
    "id", "patient_name", "phone", "service", "clinician", "start", "booked_at",
    "distance_km", "prior_no_shows", "prior_attended", "confirmed",
    "is_first_visit", "preferred_channel", "fee_pkr", "weather_flag", "status",
]
WAITLIST_FIELDS = [
    "id", "patient_name", "phone", "service", "clinician", "earliest", "latest",
    "distance_km", "priority", "waiting_since", "flexible", "fee_pkr",
]
_TRUE = {"1", "true", "yes", "y", "on"}
_FALSE = {"0", "false", "no", "n", "off", ""}


def _to_bool(value, field_name: str) -> bool:
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in _TRUE:
        return True
    if text in _FALSE:
        return False
    raise ValueError(f"{field_name}: cannot parse boolean from {value!r}")


def _clean(row: dict) -> dict:
    return {str(k).strip(): (v.strip() if isinstance(v, str) else v)
            for k, v in row.items() if k is not None and str(k).strip()}


def appointment_from_row(row: dict) -> Appointment:
    row = _clean(row)
    missing = [f for f in ("id", "patient_name", "service", "start", "booked_at")
               if not row.get(f)]
    if missing:
        raise ValueError(f"missing required field(s): {', '.join(missing)}")
    return Appointment(
        id=row["id"], patient_name=row["patient_name"], service=row["service"],
        start=row["start"], booked_at=row["booked_at"],
        clinician=row.get("clinician", "") or "",
        phone=row.get("phone", "") or "",
        distance_km=float(row.get("distance_km") or 0),
        prior_no_shows=int(float(row.get("prior_no_shows") or 0)),
        prior_attended=int(float(row.get("prior_attended") or 0)),
        confirmed=_to_bool(row.get("confirmed", False), "confirmed"),
        is_first_visit=_to_bool(row.get("is_first_visit", False), "is_first_visit"),
        preferred_channel=row.get("preferred_channel") or "whatsapp",
        fee_pkr=float(row.get("fee_pkr") or 0),
        weather_flag=row.get("weather_flag") or "unknown",
        status=row.get("status") or "scheduled",
    )


def waitlist_from_row(row: dict) -> WaitlistEntry:
    row = _clean(row)
    missing = [f for f in ("id", "patient_name", "service", "earliest", "latest")
               if not row.get(f)]
    if missing:
        raise ValueError(f"missing required field(s): {', '.join(missing)}")
    return WaitlistEntry(
        id=row["id"], patient_name=row["patient_name"], service=row["service"],
        earliest=row["earliest"], latest=row["latest"],
        clinician=row.get("clinician", "") or "",
        phone=row.get("phone", "") or "",
        distance_km=float(row.get("distance_km") or 0),
        priority=int(float(row.get("priority") or 3)),
        waiting_since=row.get("waiting_since") or None,
        flexible=_to_bool(row.get("flexible", False), "flexible"),
        fee_pkr=float(row.get("fee_pkr") or 0),
    )


def _read_rows(path: str | Path) -> list[dict]:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"input file not found: {p}")
    suffix = p.suffix.lower()
    text = p.read_text(encoding="utf-8-sig")
    if suffix == ".json":
        data = json.loads(text)
        if isinstance(data, dict):  # accept {"appointments": [...]} wrappers
            for key in ("appointments", "waitlist", "entries", "data"):
                if isinstance(data.get(key), list):
                    data = data[key]
                    break
            else:
                data = [data]
        if not isinstance(data, list):
            raise ValueError("JSON input must be a list of objects")
        return data
    if suffix == ".csv":
        return list(csv.DictReader(io.StringIO(text)))
    raise ValueError(f"unsupported input format {suffix!r}; use .csv or .json")


def _load(path, factory, label):
    rows = _read_rows(path)
    items, errors = [], []
    seen: set[str] = set()
    for i, row in enumerate(rows, start=1):
        try:
            item = factory(row)
            if item.id in seen:
                raise ValueError(f"duplicate id: {item.id}")
            seen.add(item.id)
            items.append(item)
        except (ValueError, TypeError, KeyError) as exc:
            errors.append(f"row {i}: {exc}")
    if errors:
        raise ValueError(f"invalid {label} input:\n" + "\n".join(errors))
    return items


def load_appointments(path: str | Path) -> list[Appointment]:
    return _load(path, appointment_from_row, "appointment")


def load_waitlist(path: str | Path) -> list[WaitlistEntry]:
    return _load(path, waitlist_from_row, "waitlist")


def _write(path: str | Path, rows: list[dict], fields: list[str]) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.suffix.lower() == ".json":
        p.write_text(json.dumps(rows, indent=2, ensure_ascii=False) + "\n",
                     encoding="utf-8")
    elif p.suffix.lower() == ".csv":
        with p.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)
    else:
        raise ValueError(f"unsupported output format {p.suffix!r}; use .csv or .json")
    return p


def export_appointments(appointments, path) -> Path:
    return _write(path, [a.to_dict() for a in appointments], APPOINTMENT_FIELDS)


def export_waitlist(entries, path) -> Path:
    return _write(path, [e.to_dict() for e in entries], WAITLIST_FIELDS)


def export_rows(rows: list[dict], path, fields: list[str] | None = None) -> Path:
    if fields is None:
        fields = list(rows[0].keys()) if rows else []
    # Flatten nested structures for CSV friendliness.
    flat = []
    for row in rows:
        flat.append({k: (json.dumps(v, ensure_ascii=False)
                         if isinstance(v, (list, dict)) else v)
                     for k, v in row.items()})
    return _write(path, flat, fields)
