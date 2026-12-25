# No-Show Guardian 🛡️

**Transparent no-show risk scoring, reminder planning, and waitlist backfill for clinics — Python standard library only.**

Built by **Faheem**, a developer in Lahore, Pakistan, as an honest showcase project for AI/automation work with clinics. There are no fake clients, no invented testimonials, and no paid APIs or secrets: every number in this README comes from running the included synthetic demo data.

## Why this exists

Empty slots are expensive. Published research on appointment reminders consistently finds they reduce no-shows substantially — reviews and trials commonly report reductions in the **~22–41%** range depending on setting, channel, and baseline rate. But sending everyone three messages is noisy, and sending nobody anything wastes the slot.

No-Show Guardian takes a middle path a clinic manager can actually audit:

1. **Score** each appointment's no-show risk with transparent rules (every point explained).
2. **Plan** reminders at T-72h / T-24h / T-2h, with intensity matched to risk, in **English or Roman Urdu**, respecting **quiet hours (22:00–08:00 Asia/Karachi)**.
3. **Backfill** freed slots from the waitlist, ranked by priority, waiting time, distance, and realistic travel time.
4. **Report** risk bands, expected no-shows, and **revenue at risk in PKR**, so the front desk knows who to call first.

> This tool *plans* reminders and rankings. It does not send WhatsApp/SMS messages itself — clinics keep using the channel they already have, and no patient data leaves the machine.

## Quick start

Requires Python 3.10+. No dependencies to install.

```bash
git clone <this-repo>
cd no-show-guardian
export PYTHONPATH=src          # or: pip install -e .

# 1. Generate synthetic demo data (no real patients / numbers)
python3 -m no_show_guardian demo --out examples --count 24 --seed 42 \
    --base-date 2027-01-04T09:00:00

# 2. Clinic report: bands, expected no-shows, PKR at risk
python3 -m no_show_guardian report --input examples/appointments.csv

# 3. Per-patient risk with the reason for every point
python3 -m no_show_guardian assess --input examples/appointments.csv

# 4. Reminder plan in Roman Urdu
python3 -m no_show_guardian reminders --input examples/appointments.csv \
    --now 2027-01-04T09:00:00 --language ur-roman

# 5. Who can backfill a freed slot?
python3 -m no_show_guardian backfill --input examples/appointments.csv \
    --waitlist examples/waitlist.csv --slot-id APT-005 \
    --now 2027-01-04T09:00:00
```

### Actual demo output (seed 42, 24 synthetic appointments)

The demo generator deliberately mixes reliable and risky profiles, so treat these as a mechanics check, not a claim about a typical clinic:

```
Appointments analysed : 24
Risk bands            : low=5  medium=11  high=7  critical=1
Expected no-shows     : 9.62
Expected show rate    : 59.9%
Total fees booked     : PKR 75,200
Revenue at risk       : PKR 31,142
Revenue expected      : PKR 44,058

Highest-risk appointments (call/confirm these first):
  [79 critical] APT-005  Iqra Shah - General consultation @ 2027-01-11T11:30:00+05:00  (PKR 3,000)
  ...
```

And the scoring is explainable line-by-line:

```
[79 critical] APT-005 Iqra Shah - General consultation @ 2027-01-11T11:30:00+05:00
    base +18; lead_time +12; history +26; confirmation +10; day_time +5; weather +8
```

A Roman Urdu reminder from the same run:

```
2027-01-05T08:00:00+05:00  T-2h  via whatsapp APT-012 Fatima Raza (quiet-hours adjusted)
    Assalam-o-Alaikum Fatima Raza, aaj 9:30 AM bajay aap ki Dermatology review
    appointment hai (Dr. Sara Malik ke saath). Barah-e-karam 10 minute pehle
    pohanch jayein.
```

(That T-2h reminder originally landed at 07:30, inside quiet hours, so it moved to 08:00.)

## How the risk score works

Score 1–95, bands **low <25 · medium 25–49 · high 50–74 · critical ≥75**. Rules, all in [`src/no_show_guardian/risk.py`](src/no_show_guardian/risk.py):

| Factor | Signal | Points |
|---|---|---|
| Lead time | booked >30 / >14 / >7 days ahead | +18 / +12 / +7 |
| Lead time | booked within 24h | −6 |
| History | missed >50% / >25% / any past appointments | +26 / +16 / +8 |
| History | attended all ≥3 past appointments | −10 |
| History | no history on record | +5 (unknown ≠ reliable) |
| Distance | >20 / >10 / >5 km away | +15 / +9 / +4 |
| Confirmation | confirmed / not confirmed | −15 / +10 |
| First visit | yes | +8 |
| Day/time | Monday morning, Friday afternoon, weekend, early (<09:00), late (≥19:00) | +4…+6 each |
| Weather flag | storm / rain / heat / fog / clear | +18 / +12 / +8 / +6 / −2 |

This is deliberately **not** a black-box ML model. A clinic can read why someone scored 79, disagree with a weight, and change it in one place. Weights are sensible starting points, not clinically validated coefficients — a real deployment should calibrate them against that clinic's own attendance history.

## Reminder sequences

| Risk band | Sequence | Channel logic |
|---|---|---|
| Low | T-24h | patient's preferred channel |
| Medium | T-24h, T-2h | patient's preferred channel |
| High / Critical | T-72h, T-24h, T-2h | WhatsApp; critical T-2h escalates to a **call** |

`--strategy full` forces all three reminders for everyone. Past reminders are skipped (no late blasts), cancelled/completed appointments get none, and quiet-hours shifting is flagged in the output so staff can see what moved and why.

## Waitlist backfill

For a freed slot, candidates must match the service (and clinician, if they asked for one), have the slot inside their acceptable window, and be able to physically arrive: travel time is estimated at 25 km/h plus a 30-minute buffer. Eligible patients are ranked by priority (1 = urgent), days waiting, distance, and flexibility — with reasons printed for both matches **and** exclusions.

## Confirmation state machine

```
scheduled → reminded → confirmed → checked_in → completed
    │           │           │
    └───────────┴───────────┴──→ cancelled / no_show
                └──→ reschedule_requested → scheduled
```

Invalid jumps (e.g. `completed → confirmed`) raise an error instead of corrupting the day sheet. Try it:

```bash
python3 -m no_show_guardian transition --from reminded --to confirmed
```

## Input format

CSV or JSON. Required per appointment: `id, patient_name, service, start, booked_at`. Optional: `phone, clinician, distance_km, prior_no_shows, prior_attended, confirmed, is_first_visit, preferred_channel, fee_pkr, weather_flag, status`. Datetimes are ISO-8601; naive values are interpreted as Asia/Karachi, offsets/`Z` are converted. Bad rows are reported with row numbers, and duplicate IDs are rejected. See [`examples/appointments.csv`](examples/appointments.csv) and [`examples/waitlist.csv`](examples/waitlist.csv).

Exports: `assess --out results.csv|json`, `reminders --out plan.csv|json`, `report --out report.json`.

## Use as a library

```python
from no_show_guardian import load_appointments, assess_all, plan_all, build_report

appointments = load_appointments("examples/appointments.csv")
for risk in assess_all(appointments)[:5]:
    print(risk.score, risk.band, risk.patient_name)
print(build_report(appointments)["revenue_at_risk_pkr"])
```

## Project layout

```
src/no_show_guardian/
  models.py     Appointment / WaitlistEntry + validation (Asia/Karachi)
  risk.py       transparent rule-based scoring engine
  reminders.py  T-72h/T-24h/T-2h planner, EN + Roman Urdu, quiet hours
  waitlist.py   backfill matcher with travel-time feasibility
  state.py      confirmation-tracking state machine
  reports.py    bands, expected no-shows, revenue at risk (PKR)
  io_utils.py   CSV/JSON import/export with row-level errors
  demo.py       deterministic synthetic data generator
  cli.py        demo / assess / reminders / report / backfill / transition
tests/          48 unittest tests (see TESTING.md)
examples/       generated demo CSV/JSON
```

## Tests

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
# Ran 48 tests ... OK
```

Details and CLI smoke results: [TESTING.md](TESTING.md).

## Honest limitations

- Rule weights are **not clinically validated**; calibrate per clinic before operational use.
- Weather is a staff/forecast-supplied flag, not a live forecast integration (by design: no paid APIs).
- No message sending, no database, no patient-data storage — files in, files out.
- Expected no-shows/revenue are planning estimates (sum of probabilities), not predictions about individuals. Please don't use a risk score to deny anyone care; use it to remind and support them.

## About the author

I'm **Faheem**, a developer based in Lahore building AI/automation tools for local businesses, including clinics. This is a portfolio/showcase project demonstrating the kind of system I can build and customise — e.g. wiring the reminder plan into a clinic's existing WhatsApp workflow, or calibrating the scoring rules on real (consented, anonymised) attendance data.

## License

[MIT](LICENSE) © Faheem
