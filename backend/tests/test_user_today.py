"""Date logic for the user's own 'today'. Run from backend/: python -m unittest tests.test_user_today -v"""

import os
import time
import unittest
from datetime import datetime, timezone

# Importing the agent builds Gemini clients, which need some key present; no call is made
os.environ.setdefault("GOOGLE_API_KEY", "test-key-not-real")

from schemas import QueryRequest, ResumeRequest
from services.agent_service import _system_prompt
from services.user_today import user_today

# 2026-12-14 01:00 UTC is still the evening of Dec 13 in Boston and already Dec 14 in India
NOW = datetime(2026, 12, 14, 1, 0, tzinfo=timezone.utc)


class UserTodayTests(unittest.TestCase):
    def setUp(self):
        self._tz = os.environ.get("TZ")
        os.environ["TZ"] = "UTC"  # the server clock the fallback should follow
        time.tzset()

    def tearDown(self):
        if self._tz is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = self._tz
        time.tzset()

    def test_new_york_is_still_the_13th(self):
        self.assertEqual(user_today("America/New_York", NOW).isoformat(), "2026-12-13")

    def test_kolkata_is_already_the_14th(self):
        self.assertEqual(user_today("Asia/Kolkata", NOW).isoformat(), "2026-12-14")

    def test_los_angeles(self):
        self.assertEqual(user_today("America/Los_Angeles", NOW).isoformat(), "2026-12-13")

    def test_missing_zone_falls_back_to_server_date(self):
        self.assertEqual(user_today(None, NOW).isoformat(), "2026-12-14")
        self.assertEqual(user_today("", NOW).isoformat(), "2026-12-14")

    def test_invalid_zones_fall_back_without_error(self):
        for bad in ("Mars/Phobos", "x" * 500, "../etc/passwd", "America/", "\x00", "   "):
            with self.subTest(bad=bad):
                self.assertEqual(user_today(bad, NOW).isoformat(), "2026-12-14")

    def test_no_arguments_uses_the_real_clock(self):
        self.assertEqual(user_today(), datetime.now(timezone.utc).date())

    def test_requests_accept_any_timezone_text(self):
        # A bad zone must never turn into a 422
        self.assertEqual(QueryRequest(message="hi", timezone="Mars/Phobos").timezone, "Mars/Phobos")
        self.assertIsNone(QueryRequest(message="hi").timezone)
        self.assertIsNone(ResumeRequest(approved=True).timezone)
        self.assertEqual(ResumeRequest(approved=True, timezone="x" * 500).approved, True)

    def test_prompt_wording_unchanged(self):
        today = user_today("America/New_York", NOW)
        self.assertTrue(_system_prompt(today).endswith(" Today's date is 2026-12-13."))
        self.assertRegex(_system_prompt(), r" Today's date is \d{4}-\d{2}-\d{2}\.$")


if __name__ == "__main__":
    unittest.main()
