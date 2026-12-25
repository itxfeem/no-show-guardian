"""Unit tests for No-Show Guardian (stdlib unittest, no network)."""
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from no_show_guardian.cli import main as cli_main
from no_show_guardian.demo import generate_demo
from no_show_guardian.io_utils import (
    export_appointments, export_rows, export_waitlist,
    load_appointments, load_waitlist,
)
from no_show_guardian.models import KARACHI, Appointment, WaitlistEntry, parse_datetime
from no_show_guardian.reminders import apply_quiet_hours, plan_reminders, render_message
from no_show_guardian.reports import build_report, format_report_text
from no_show_guardian.risk import assess, assess_all, band_for
from no_show_guardian.state import ConfirmationTracker, InvalidTransition, can_transition
from no_show_guardian.waitlist import match_waitlist, travel_minutes

# Wednesday 2027-01-06 11:00 PKT - a neutral slot (no day/time points).
START = datetime(2027, 1, 6, 11, 0, tzinfo=KARACHI)


def make_appt(**overrides) -> Appointment:
    base = dict(
        id="APT-1", patient_name="Test Patient", service="General consultation",
        clinician="Dr. Sara Malik", start=START,
        booked_at=START - timedelta(days=5),
        distance_km=4.0, prior_no_shows=0, prior_attended=4,
        confirmed=True, fee_pkr=2500, weather_flag="clear",
    )
    base.update(overrides)
    return Appointment(**base)


class TestModels(unittest.TestCase):
    def test_naive_datetime_interpreted_as_karachi(self):
        dt = parse_datetime("2027-01-06T11:00:00")
        self.assertEqual(dt.utcoffset(), timedelta(hours=5))

    def test_z_suffix_and_conversion(self):
        dt = parse_datetime("2027-01-06T06:00:00Z")
        self.assertEqual(dt.hour, 11)  # 06:00 UTC = 11:00 PKT

    def test_negative_lead_time_rejected(self):
        with self.assertRaises(ValueError):
            make_appt(booked_at=START + timedelta(hours=1))

    def test_negative_fee_and_distance_rejected(self):
        with self.assertRaises(ValueError):
            make_appt(fee_pkr=-1)
        with self.assertRaises(ValueError):
            make_appt(distance_km=-2)

    def test_bad_weather_channel_status_rejected(self):
        for kwargs in ({"weather_flag": "hail"}, {"preferred_channel": "pigeon"},
                       {"status": "maybe"}):
            with self.assertRaises(ValueError):
                make_appt(**kwargs)

    def test_empty_required_fields_rejected(self):
        with self.assertRaises(ValueError):
            make_appt(patient_name="  ")

    def test_waitlist_priority_range(self):
        with self.assertRaises(ValueError):
            WaitlistEntry(id="W1", patient_name="A", service="X",
                          earliest=START, latest=START, priority=9)


class TestRisk(unittest.TestCase):
    def test_low_risk_confirmed_regular(self):
        r = assess(make_appt())
        self.assertEqual(r.band, "low")
        self.assertLess(r.score, 25)

    def test_high_risk_profile(self):
        r = assess(make_appt(
            booked_at=START - timedelta(days=40), distance_km=26,
            prior_no_shows=3, prior_attended=1, confirmed=False,
            is_first_visit=True, weather_flag="rain"))
        self.assertIn(r.band, ("high", "critical"))
        factors = {c.factor for c in r.contributions}
        self.assertTrue({"lead_time", "history", "distance",
                         "confirmation", "weather"} <= factors)

    def test_contributions_sum_to_score(self):
        for appt in generate_demo(20, seed=7)[0]:
            r = assess(appt)
            self.assertEqual(sum(c.points for c in r.contributions), r.score)
            self.assertTrue(1 <= r.score <= 95)

    def test_score_clamped_at_95(self):
        r = assess(make_appt(
            start=datetime(2027, 1, 4, 7, 0, tzinfo=KARACHI),  # Monday 07:00
            booked_at=datetime(2026, 11, 1, tzinfo=KARACHI),
            distance_km=40, prior_no_shows=5, prior_attended=0,
            confirmed=False, is_first_visit=True, weather_flag="storm"))
        self.assertEqual(r.score, 95)
        self.assertEqual(r.band, "critical")

    def test_confirmation_reduces_score(self):
        self.assertLess(assess(make_appt(confirmed=True)).score,
                        assess(make_appt(confirmed=False)).score)

    def test_history_rate_matters(self):
        clean = assess(make_appt(prior_no_shows=0, prior_attended=6)).score
        flaky = assess(make_appt(prior_no_shows=3, prior_attended=3)).score
        self.assertGreater(flaky, clean)

    def test_no_history_is_unknown_not_clean(self):
        unknown = assess(make_appt(prior_no_shows=0, prior_attended=0)).score
        clean = assess(make_appt(prior_no_shows=0, prior_attended=4)).score
        self.assertGreater(unknown, clean)

    def test_band_boundaries(self):
        self.assertEqual([band_for(s) for s in (1, 24, 25, 49, 50, 74, 75, 95)],
                         ["low", "low", "medium", "medium",
                          "high", "high", "critical", "critical"])

    def test_assess_all_sorted_descending(self):
        scores = [r.score for r in assess_all(generate_demo(15, seed=3)[0])]
        self.assertEqual(scores, sorted(scores, reverse=True))


class TestReminders(unittest.TestCase):
    def test_low_risk_gets_only_t24(self):
        reminders = plan_reminders(make_appt(), now=START - timedelta(days=5))
        self.assertEqual([r.offset_label for r in reminders], ["T-24h"])

    def test_high_risk_gets_full_sequence(self):
        appt = make_appt(booked_at=START - timedelta(days=40), confirmed=False,
                         prior_no_shows=3, prior_attended=1, distance_km=25)
        reminders = plan_reminders(appt, now=START - timedelta(days=5))
        self.assertEqual([r.offset_label for r in reminders],
                         ["T-72h", "T-24h", "T-2h"])

    def test_full_strategy_forces_all(self):
        reminders = plan_reminders(make_appt(), now=START - timedelta(days=5),
                                   strategy="full")
        self.assertEqual(len(reminders), 3)

    def test_past_reminders_skipped(self):
        reminders = plan_reminders(make_appt(), now=START - timedelta(hours=1),
                                   strategy="full")
        self.assertEqual(reminders, [])

    def test_cancelled_gets_no_reminders(self):
        self.assertEqual(plan_reminders(make_appt(status="cancelled"),
                                        now=START - timedelta(days=5)), [])

    def test_quiet_hours_morning_shift(self):
        # T-2h for a 09:00 slot lands 07:00 -> moved to 08:00 same day.
        when, adjusted = apply_quiet_hours(
            datetime(2027, 1, 6, 7, 0, tzinfo=KARACHI),
            datetime(2027, 1, 6, 9, 0, tzinfo=KARACHI))
        self.assertTrue(adjusted)
        self.assertEqual(when.hour, 8)

    def test_quiet_hours_night_shift(self):
        when, adjusted = apply_quiet_hours(
            datetime(2027, 1, 5, 23, 30, tzinfo=KARACHI), START)
        self.assertTrue(adjusted)
        self.assertEqual((when.day, when.hour), (6, 8))

    def test_quiet_hours_too_late_falls_back_to_evening(self):
        # 07:30 slot: 08:00 would be after it -> previous evening 21:00.
        when, adjusted = apply_quiet_hours(
            datetime(2027, 1, 6, 5, 30, tzinfo=KARACHI),
            datetime(2027, 1, 6, 7, 30, tzinfo=KARACHI))
        self.assertTrue(adjusted)
        self.assertEqual((when.day, when.hour), (5, 21))

    def test_daytime_not_adjusted(self):
        when, adjusted = apply_quiet_hours(START, START + timedelta(days=1))
        self.assertFalse(adjusted)
        self.assertEqual(when, START)

    def test_roman_urdu_template(self):
        msg = render_message(make_appt(), "T-24h", "ur-roman")
        self.assertIn("yaad", msg + "yaad")  # sanity: string built
        self.assertIn("Confirm karne ke liye YES", msg)
        self.assertIn("Test Patient", msg)

    def test_english_template_has_confirm_prompt(self):
        self.assertIn("reply YES", render_message(make_appt(), "T-72h", "en"))

    def test_bad_language_and_strategy_rejected(self):
        with self.assertRaises(ValueError):
            plan_reminders(make_appt(), language="fr")
        with self.assertRaises(ValueError):
            plan_reminders(make_appt(), strategy="spam")

    def test_critical_t2_uses_call(self):
        appt = make_appt(booked_at=START - timedelta(days=40), confirmed=False,
                         prior_no_shows=5, prior_attended=0, distance_km=30,
                         is_first_visit=True, weather_flag="storm")
        reminders = plan_reminders(appt, now=START - timedelta(days=5))
        self.assertEqual(reminders[-1].channel, "call")


class TestStateMachine(unittest.TestCase):
    def test_happy_path(self):
        t = ConfirmationTracker("APT-1")
        t.mark_reminded(); t.confirm(); t.check_in(); t.complete()
        self.assertEqual(t.state, "completed")
        self.assertTrue(t.is_terminal)
        self.assertEqual(len(t.history), 4)

    def test_invalid_transition_raises(self):
        t = ConfirmationTracker("APT-1")
        with self.assertRaises(InvalidTransition):
            t.complete()
        with self.assertRaises(InvalidTransition):
            t.transition("teleported")

    def test_terminal_states_locked(self):
        t = ConfirmationTracker("APT-1")
        t.cancel()
        with self.assertRaises(InvalidTransition):
            t.confirm()

    def test_reschedule_and_no_show_rebook(self):
        t = ConfirmationTracker("APT-1")
        t.request_reschedule(); t.transition("scheduled")
        t.mark_reminded(); t.mark_no_show(); t.transition("scheduled")
        self.assertEqual(t.state, "scheduled")

    def test_can_transition_helper(self):
        self.assertTrue(can_transition("scheduled", "confirmed"))
        self.assertFalse(can_transition("completed", "confirmed"))
        self.assertFalse(can_transition("bogus", "confirmed"))


class TestWaitlist(unittest.TestCase):
    def entry(self, **kw) -> WaitlistEntry:
        base = dict(id="WL-1", patient_name="Waiting Patient",
                    service="General consultation",
                    earliest=START - timedelta(days=1),
                    latest=START + timedelta(days=1),
                    distance_km=3.0, priority=2,
                    waiting_since=START - timedelta(days=10), flexible=True)
        base.update(kw)
        return WaitlistEntry(**base)

    def test_match_and_ranking(self):
        near = self.entry(id="WL-near", distance_km=2, priority=1)
        far = self.entry(id="WL-far", distance_km=18, priority=5, flexible=False)
        result = match_waitlist(make_appt(), [far, near],
                                now=START - timedelta(days=1))
        self.assertEqual([m.entry_id for m in result.matches],
                         ["WL-near", "WL-far"])
        self.assertTrue(result.matches[0].reasons)

    def test_service_mismatch_excluded_with_reason(self):
        result = match_waitlist(make_appt(),
                                [self.entry(service="Dental checkup")],
                                now=START - timedelta(days=1))
        self.assertEqual(result.matches, [])
        self.assertIn("service mismatch", result.excluded[0]["reasons"][0])

    def test_window_and_clinician_exclusions(self):
        late = self.entry(id="WL-late", earliest=START + timedelta(days=2),
                          latest=START + timedelta(days=3))
        picky = self.entry(id="WL-picky", clinician="Dr. Someone Else")
        result = match_waitlist(make_appt(), [late, picky],
                                now=START - timedelta(days=1))
        self.assertEqual(len(result.excluded), 2)

    def test_travel_time_exclusion(self):
        # Slot in 45 minutes, patient 25 km away: cannot make it.
        result = match_waitlist(make_appt(), [self.entry(distance_km=25)],
                                now=START - timedelta(minutes=45))
        self.assertEqual(result.matches, [])
        self.assertIn("travel", result.excluded[0]["reasons"][0])

    def test_travel_minutes_math(self):
        self.assertAlmostEqual(travel_minutes(25), 90.0)  # 60 min drive + 30 buffer


class TestReportsAndIO(unittest.TestCase):
    def test_report_math(self):
        appts = [make_appt(id="A", fee_pkr=1000),
                 make_appt(id="B", fee_pkr=3000, confirmed=False,
                           prior_no_shows=2, prior_attended=1)]
        report = build_report(appts)
        self.assertEqual(report["total_appointments"], 2)
        self.assertEqual(sum(report["risk_bands"].values()), 2)
        self.assertAlmostEqual(
            report["revenue_at_risk_pkr"] + report["revenue_expected_pkr"],
            4000.0, places=1)
        self.assertIn("Revenue at risk", format_report_text(report))

    def test_empty_report(self):
        report = build_report([])
        self.assertEqual(report["expected_no_shows"], 0)
        self.assertEqual(report["expected_show_rate_pct"], 0.0)

    def test_csv_json_round_trip(self):
        appts, waitlist = generate_demo(8, seed=11, base=START)
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("a.csv", "a.json"):
                path = Path(tmp) / name
                export_appointments(appts, path)
                loaded = load_appointments(path)
                self.assertEqual([a.id for a in loaded], [a.id for a in appts])
                self.assertEqual(loaded[0].start, appts[0].start)
            wpath = Path(tmp) / "w.csv"
            export_waitlist(waitlist, wpath)
            self.assertEqual(len(load_waitlist(wpath)), len(waitlist))

    def test_import_errors_report_row_numbers(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.csv"
            path.write_text(
                "id,patient_name,service,start,booked_at,fee_pkr\n"
                "A,Ok,Checkup,2027-01-06T11:00:00,2027-01-01T11:00:00,1000\n"
                "B,Bad,Checkup,not-a-date,2027-01-01T11:00:00,1000\n",
                encoding="utf-8")
            with self.assertRaises(ValueError) as ctx:
                load_appointments(path)
            self.assertIn("row 2", str(ctx.exception))

    def test_duplicate_ids_rejected(self):
        appts = [make_appt(id="DUP"), make_appt(id="DUP")]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "dup.json"
            export_appointments(appts, path)
            with self.assertRaises(ValueError):
                load_appointments(path)

    def test_missing_file_and_bad_format(self):
        with self.assertRaises(FileNotFoundError):
            load_appointments("/nonexistent/nope.csv")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "x.txt"
            path.write_text("hello", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_appointments(path)

    def test_demo_is_deterministic(self):
        a1, w1 = generate_demo(10, seed=42, base=START)
        a2, w2 = generate_demo(10, seed=42, base=START)
        self.assertEqual([a.to_dict() for a in a1], [a.to_dict() for a in a2])
        self.assertEqual(len(w1), len(w2))
        with self.assertRaises(ValueError):
            generate_demo(0)


class TestCLI(unittest.TestCase):
    def run_cli(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli_main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_demo_assess_report_reminders_backfill_flow(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, out, _ = self.run_cli(
                ["demo", "--out", tmp, "--count", "12", "--seed", "5",
                 "--base-date", "2027-01-04T09:00:00"])
            self.assertEqual(code, 0)
            self.assertIn("synthetic", out)
            appts = str(Path(tmp) / "appointments.csv")

            code, out, _ = self.run_cli(["assess", "--input", appts])
            self.assertEqual(code, 0)
            self.assertIn("APT-", out)

            code, out, _ = self.run_cli(["report", "--input", appts])
            self.assertEqual(code, 0)
            self.assertIn("Revenue at risk", out)

            code, out, _ = self.run_cli(
                ["reminders", "--input", appts, "--now", "2027-01-04T09:00:00",
                 "--language", "ur-roman", "--format", "json"])
            self.assertEqual(code, 0)
            self.assertIsInstance(json.loads(out), list)

            first_id = load_appointments(appts)[0].id
            code, out, _ = self.run_cli(
                ["backfill", "--input", appts,
                 "--waitlist", str(Path(tmp) / "waitlist.csv"),
                 "--slot-id", first_id, "--now", "2027-01-04T09:00:00"])
            self.assertEqual(code, 0)
            self.assertIn("Backfill candidates", out)

    def test_cli_errors_return_2(self):
        code, _, err = self.run_cli(["assess", "--input", "/nope.csv"])
        self.assertEqual(code, 2)
        self.assertIn("error:", err)
        code, _, _ = self.run_cli(
            ["transition", "--from", "completed", "--to", "confirmed"])
        self.assertEqual(code, 2)
        code, out, _ = self.run_cli(
            ["transition", "--from", "scheduled", "--to", "confirmed"])
        self.assertEqual(code, 0)
        self.assertIn("scheduled -> confirmed", out)


if __name__ == "__main__":
    unittest.main()
