"""Clinic-level reports: risk bands, expected no-shows, revenue at risk (PKR)."""
from __future__ import annotations

from collections import Counter, defaultdict

from .models import Appointment
from .risk import RiskAssessment, assess_all

BANDS = ("low", "medium", "high", "critical")


def build_report(appointments: list[Appointment],
                 assessments: list[RiskAssessment] | None = None) -> dict:
    assessments = assessments if assessments is not None else assess_all(appointments)
    by_id = {a.id: a for a in appointments}
    bands = Counter(r.band for r in assessments)
    expected_no_shows = sum(r.probability for r in assessments)
    revenue_at_risk = sum(by_id[r.appointment_id].fee_pkr * r.probability
                          for r in assessments if r.appointment_id in by_id)
    total_fee = sum(a.fee_pkr for a in appointments)

    def group(key_fn):
        agg: dict[str, dict] = defaultdict(
            lambda: {"appointments": 0, "expected_no_shows": 0.0, "revenue_at_risk_pkr": 0.0})
        for r in assessments:
            appt = by_id.get(r.appointment_id)
            if appt is None:
                continue
            g = agg[key_fn(appt)]
            g["appointments"] += 1
            g["expected_no_shows"] += r.probability
            g["revenue_at_risk_pkr"] += appt.fee_pkr * r.probability
        return {k: {"appointments": v["appointments"],
                    "expected_no_shows": round(v["expected_no_shows"], 2),
                    "revenue_at_risk_pkr": round(v["revenue_at_risk_pkr"], 2)}
                for k, v in sorted(agg.items())}

    return {
        "total_appointments": len(appointments),
        "risk_bands": {b: bands.get(b, 0) for b in BANDS},
        "expected_no_shows": round(expected_no_shows, 2),
        "expected_show_rate_pct": (
            round(100.0 * (1 - expected_no_shows / len(appointments)), 1)
            if appointments else 0.0),
        "total_fee_pkr": round(total_fee, 2),
        "revenue_at_risk_pkr": round(revenue_at_risk, 2),
        "revenue_expected_pkr": round(total_fee - revenue_at_risk, 2),
        "by_service": group(lambda a: a.service),
        "by_clinician": group(lambda a: a.clinician or "(unassigned)"),
        "by_day": group(lambda a: a.start.strftime("%Y-%m-%d (%a)")),
        "top_risk": [
            {"appointment_id": r.appointment_id, "patient_name": r.patient_name,
             "service": r.service, "start": r.start, "score": r.score, "band": r.band,
             "fee_pkr": by_id[r.appointment_id].fee_pkr if r.appointment_id in by_id else 0}
            for r in assessments[:10]
        ],
        "note": ("Expected values sum each appointment's risk probability; "
                 "they are planning estimates, not predictions about individuals."),
    }


def format_report_text(report: dict) -> str:
    bands = report["risk_bands"]
    lines = [
        "No-Show Guardian - clinic risk report",
        "=" * 44,
        f"Appointments analysed : {report['total_appointments']}",
        f"Risk bands            : low={bands['low']}  medium={bands['medium']}  "
        f"high={bands['high']}  critical={bands['critical']}",
        f"Expected no-shows     : {report['expected_no_shows']}",
        f"Expected show rate    : {report['expected_show_rate_pct']}%",
        f"Total fees booked     : PKR {report['total_fee_pkr']:,.0f}",
        f"Revenue at risk       : PKR {report['revenue_at_risk_pkr']:,.0f}",
        f"Revenue expected      : PKR {report['revenue_expected_pkr']:,.0f}",
        "",
        "Highest-risk appointments (call/confirm these first):",
    ]
    for item in report["top_risk"]:
        lines.append(
            f"  [{item['score']:>2} {item['band']:<8}] {item['appointment_id']}  "
            f"{item['patient_name']} - {item['service']} @ {item['start']}  "
            f"(PKR {item['fee_pkr']:,.0f})")
    if not report["top_risk"]:
        lines.append("  (none)")
    lines += ["", report["note"]]
    return "\n".join(lines)
