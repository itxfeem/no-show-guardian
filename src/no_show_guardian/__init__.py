"""No-Show Guardian: transparent clinic no-show risk + reminder planning.

Built by Faheem (Lahore) as an honest showcase project for AI/automation
work with clinics. Standard library only; no paid APIs, no secrets.
"""
from .demo import generate_demo
from .io_utils import load_appointments, load_waitlist
from .models import KARACHI, Appointment, WaitlistEntry
from .reminders import plan_all, plan_reminders
from .reports import build_report, format_report_text
from .risk import assess, assess_all, band_for
from .state import ConfirmationTracker, InvalidTransition, can_transition
from .waitlist import match_waitlist

__version__ = "1.0.0"
__all__ = [
    "Appointment", "WaitlistEntry", "KARACHI",
    "assess", "assess_all", "band_for",
    "plan_reminders", "plan_all",
    "match_waitlist", "build_report", "format_report_text",
    "ConfirmationTracker", "InvalidTransition", "can_transition",
    "load_appointments", "load_waitlist", "generate_demo",
    "__version__",
]
