"""The demo's sample data ends on the visitor's today.
Run from backend/: python -m unittest tests.test_demo_seed_date -v"""

import atexit
import os
import shutil
import tempfile
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

# Throwaway files only, set before the app is imported
_tmp = tempfile.mkdtemp(prefix="bnm_demo_seed_")
atexit.register(shutil.rmtree, _tmp, ignore_errors=True)
os.environ.update(
    DATABASE_URL=f"sqlite+aiosqlite:///{_tmp}/test.db",
    CHECKPOINTS_DB_PATH=f"{_tmp}/ckpt.db",
    DEMO_MODE="true",
    DEMO_STARTS_PER_IP_PER_HOUR="100",  # the tests start several demos from one address
    JWT_SECRET="t" * 48,
    WARM_UP="false",  # no startup calls to Gemini from the tests
    GOOGLE_API_KEY="test-key-not-real",  # the agent builds Gemini clients on import; no call is made
)

from fastapi.testclient import TestClient  # noqa: E402

import main  # noqa: E402
from services.user_today import user_today  # noqa: E402

# 2026-12-14 01:00 UTC: still the evening of Dec 13 in New York
NOW = datetime(2026, 12, 14, 1, 0, tzinfo=timezone.utc)


def _latest_date(client, token):
    rows = client.get("/transactions", headers={"Authorization": f"Bearer {token}"}).json()
    return max(r["date"] for r in rows), len(rows)


class DemoSeedDateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Fix the clock the zone lookup uses; the rest of the app is untouched
        cls._p = patch("services.demo_service.user_today", lambda tz=None: user_today(tz, NOW))
        cls._p.start()
        cls._c = TestClient(main.app)
        cls.client = cls._c.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls._c.__exit__(None, None, None)
        cls._p.stop()

    def _start(self, body=None):
        r = self.client.post("/demo/start", **({"json": body} if body is not None else {}))
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["access_token"]

    def test_new_york_has_nothing_after_the_13th(self):
        latest, n = _latest_date(self.client, self._start({"timezone": "America/New_York"}))
        self.assertGreater(n, 0)
        self.assertEqual(latest, "2026-12-13")

    def test_kolkata_ends_on_the_14th(self):
        latest, _ = _latest_date(self.client, self._start({"timezone": "Asia/Kolkata"}))
        self.assertEqual(latest, "2026-12-14")

    def test_no_zone_and_no_body_still_work(self):
        for body in (None, {}, {"timezone": None}):
            with self.subTest(body=body):
                latest, n = _latest_date(self.client, self._start(body))
                self.assertGreater(n, 0)
                self.assertLessEqual(latest, user_today(None, NOW).isoformat())

    def test_invalid_zone_falls_back_without_error(self):
        latest, n = _latest_date(self.client, self._start({"timezone": "Mars/Phobos"}))
        self.assertGreater(n, 0)
        self.assertLessEqual(latest, user_today(None, NOW).isoformat())


if __name__ == "__main__":
    unittest.main()
