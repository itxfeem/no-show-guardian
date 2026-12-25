# Testing

All results below are from actually running the commands shown, on
Python 3.12.3, standard library only (no network, no paid APIs).

## Unit tests

```bash
cd no-show-guardian
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

Result:

```
----------------------------------------------------------------------
Ran 48 tests in 0.027s

OK
```

Coverage by area (`tests/test_no_show_guardian.py`):

| Area | Tests | What is checked |
|---|---:|---|
| Models / validation | 7 | Asia/Karachi interpretation of naive datetimes, `Z`/offset conversion, negative lead time, negative fee/distance, bad weather/channel/status, empty required fields, waitlist priority range |
| Risk engine | 9 | low vs high profiles, contributions sum exactly to the score, 1–95 clamping, confirmation/history/no-history effects, band boundaries (24/25, 49/50, 74/75), sorted output |
| Reminder planner | 13 | risk-based sequences (low=T-24h only, high=full T-72/24/2h), `--strategy full`, past reminders skipped, cancelled gets none, quiet-hours morning/night/too-late shifts, EN + Roman Urdu templates, bad language/strategy rejected, critical T-2h escalates to call |
| State machine | 5 | happy path to `completed`, invalid jumps raise, terminal states locked, reschedule + no-show rebook paths, `can_transition` helper |
| Waitlist backfill | 5 | ranking order, service/window/clinician exclusions with reasons, travel-time infeasibility, travel-minutes maths |
| Reports & I/O | 7 | report maths (at-risk + expected = total fees), empty report, CSV **and** JSON round-trips, row-numbered import errors, duplicate-ID rejection, missing file / bad format, deterministic demo data |
| CLI | 2 | full demo → assess → report → reminders (Roman Urdu JSON) → backfill flow; error paths return exit code 2 |

## CLI smoke test (actual run)

```bash
export PYTHONPATH=src
python3 -m no_show_guardian demo --out examples --count 24 --seed 42 \
    --base-date 2027-01-04T09:00:00
# Wrote 24 demo appointments and 8 waitlist entries to examples/
# (appointments.csv/.json, waitlist.csv)

python3 -m no_show_guardian report --input examples/appointments.csv
# Appointments analysed : 24
# Risk bands            : low=5  medium=11  high=7  critical=1
# Expected no-shows     : 9.62
# Expected show rate    : 59.9%
# Total fees booked     : PKR 75,200
# Revenue at risk       : PKR 31,142
# Revenue expected      : PKR 44,058
# Top risk: [79 critical] APT-005 Iqra Shah - General consultation

python3 -m no_show_guardian assess --input examples/appointments.json --format json
# 24 JSON rows; top = APT-005, score 79

python3 -m no_show_guardian reminders --input examples/appointments.csv \
    --now 2027-01-04T09:00:00 --language ur-roman
# Roman Urdu plan printed, including a quiet-hours-adjusted T-2h
# reminder moved from 07:30 to 08:00 Asia/Karachi.

python3 -m no_show_guardian reminders --input examples/appointments.csv \
    --now 2027-01-04T09:00:00 --out /tmp/reminders.csv
# Wrote 48 planned reminders to /tmp/reminders.csv

python3 -m no_show_guardian backfill --input examples/appointments.csv \
    --waitlist examples/waitlist.csv --slot-id APT-005 \
    --now 2027-01-04T09:00:00
# 3 ranked matches (top: WL-002 Ahmed Shah, score 67),
# 5 excluded with printed reasons (service/clinician mismatch).

python3 -m no_show_guardian transition --from reminded --to confirmed
# APT-001: reminded -> confirmed

python3 -m compileall -q src tests   # OK
```

Note: the demo generator deliberately mixes reliable and risky synthetic
profiles, so the 59.9% expected show rate is a mechanics check of the
scoring/reporting code — not a claim about any real clinic.
