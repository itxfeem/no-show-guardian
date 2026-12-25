"""Command-line interface: demo / assess / reminders / report / backfill / transition."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .demo import generate_demo
from .io_utils import (export_appointments, export_rows, export_waitlist,
                       load_appointments, load_waitlist)
from .models import parse_datetime
from .reminders import plan_all
from .reports import build_report, format_report_text
from .risk import assess_all
from .state import ConfirmationTracker, InvalidTransition
from .waitlist import match_waitlist


def _print_json(data) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False))


def _cmd_demo(args) -> int:
    base = parse_datetime(args.base_date) if args.base_date else None
    appointments, waitlist = generate_demo(args.count, seed=args.seed, base=base)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    export_appointments(appointments, out / "appointments.csv")
    export_appointments(appointments, out / "appointments.json")
    export_waitlist(waitlist, out / "waitlist.csv")
    print(f"Wrote {len(appointments)} demo appointments and {len(waitlist)} "
          f"waitlist entries to {out}/ (appointments.csv/.json, waitlist.csv)")
    print("All names and phone numbers are synthetic demo data.")
    return 0


def _cmd_assess(args) -> int:
    appointments = load_appointments(args.input)
    results = [r.to_dict() for r in assess_all(appointments)]
    if args.out:
        export_rows(results, args.out)
        print(f"Wrote {len(results)} risk assessments to {args.out}")
    elif args.format == "json":
        _print_json(results)
    else:
        for r in results:
            why = "; ".join(f"{c['factor']} {c['points']:+d}" for c in r["contributions"])
            print(f"[{r['score']:>2} {r['band']:<8}] {r['appointment_id']} "
                  f"{r['patient_name']} - {r['service']} @ {r['start']}\n    {why}")
    return 0


def _cmd_reminders(args) -> int:
    appointments = load_appointments(args.input)
    now = parse_datetime(args.now) if args.now else None
    reminders = plan_all(appointments, now=now, language=args.language,
                         strategy=args.strategy)
    rows = [r.to_dict() for r in reminders]
    if args.out:
        export_rows(rows, args.out)
        print(f"Wrote {len(rows)} planned reminders to {args.out}")
    elif args.format == "json":
        _print_json(rows)
    else:
        for r in rows:
            adj = " (quiet-hours adjusted)" if r["quiet_hours_adjusted"] else ""
            print(f"{r['scheduled_at']}  {r['offset']:<6} via {r['channel']:<8} "
                  f"{r['appointment_id']} {r['patient_name']}{adj}\n    {r['message']}")
        if not rows:
            print("No future reminders to plan (all offsets are in the past).")
    return 0


def _cmd_report(args) -> int:
    appointments = load_appointments(args.input)
    report = build_report(appointments)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(f"Wrote report to {args.out}")
    print(format_report_text(report))
    return 0


def _cmd_backfill(args) -> int:
    appointments = load_appointments(args.input)
    waitlist = load_waitlist(args.waitlist)
    slot = next((a for a in appointments if a.id == args.slot_id), None)
    if slot is None:
        print(f"error: no appointment with id {args.slot_id!r}", file=sys.stderr)
        return 2
    now = parse_datetime(args.now) if args.now else None
    result = match_waitlist(slot, waitlist, now=now)
    if args.format == "json":
        _print_json(result.to_dict())
    else:
        print(f"Backfill candidates for {slot.id} ({slot.service} @ {slot.start.isoformat()}):")
        for m in result.matches:
            print(f"  {m.entry_id} {m.patient_name}  score={m.score:.0f}  "
                  f"travel~{m.travel_minutes:.0f} min  [{'; '.join(m.reasons)}]")
        if not result.matches:
            print("  (no eligible waitlist patients)")
        for ex in result.excluded:
            print(f"  excluded {ex['entry_id']} {ex['patient_name']}: "
                  f"{'; '.join(ex['reasons'])}")
    return 0


def _cmd_transition(args) -> int:
    tracker = ConfirmationTracker(args.appointment_id, state=args.from_state)
    try:
        entry = tracker.transition(args.to_state, note=args.note)
    except InvalidTransition as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(f"{args.appointment_id}: {entry.from_state} -> {entry.to_state} "
          f"at {entry.at.isoformat()}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="no-show-guardian",
        description="Clinic no-show risk scoring, reminder planning, "
                    "waitlist backfill and revenue-at-risk reports.")
    sub = p.add_subparsers(dest="command", required=True)

    d = sub.add_parser("demo", help="generate synthetic demo CSV/JSON data")
    d.add_argument("--out", default="demo-data")
    d.add_argument("--count", type=int, default=24)
    d.add_argument("--seed", type=int, default=42)
    d.add_argument("--base-date", help="ISO date/datetime to anchor the demo week")
    d.set_defaults(func=_cmd_demo)

    a = sub.add_parser("assess", help="score no-show risk for appointments CSV/JSON")
    a.add_argument("--input", required=True)
    a.add_argument("--format", choices=["text", "json"], default="text")
    a.add_argument("--out", help="export to .csv or .json instead of printing")
    a.set_defaults(func=_cmd_assess)

    r = sub.add_parser("reminders", help="plan T-72h/T-24h/T-2h reminders")
    r.add_argument("--input", required=True)
    r.add_argument("--now", help="ISO datetime 'now' (default: current time)")
    r.add_argument("--language", choices=["en", "ur-roman"], default="en")
    r.add_argument("--strategy", choices=["risk_based", "full"], default="risk_based")
    r.add_argument("--format", choices=["text", "json"], default="text")
    r.add_argument("--out", help="export to .csv or .json instead of printing")
    r.set_defaults(func=_cmd_reminders)

    rep = sub.add_parser("report", help="risk bands / expected no-shows / PKR at risk")
    rep.add_argument("--input", required=True)
    rep.add_argument("--out", help="also write the full report as JSON here")
    rep.set_defaults(func=_cmd_report)

    b = sub.add_parser("backfill", help="rank waitlist patients for a freed slot")
    b.add_argument("--input", required=True, help="appointments CSV/JSON")
    b.add_argument("--waitlist", required=True, help="waitlist CSV/JSON")
    b.add_argument("--slot-id", required=True)
    b.add_argument("--now", help="ISO datetime 'now' (default: slot booking time)")
    b.add_argument("--format", choices=["text", "json"], default="text")
    b.set_defaults(func=_cmd_backfill)

    t = sub.add_parser("transition", help="check a confirmation state transition")
    t.add_argument("--appointment-id", default="APT-001")
    t.add_argument("--from", dest="from_state", required=True)
    t.add_argument("--to", dest="to_state", required=True)
    t.add_argument("--note", default="")
    t.set_defaults(func=_cmd_transition)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (ValueError, FileNotFoundError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
