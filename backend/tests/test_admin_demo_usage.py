"""GET /admin/demo-usage and the demo usage log behind it.
Throwaway database; Gemini is never called (questions are counted through the limit checks only).
Run from backend/: python -m unittest tests.test_admin_demo_usage -v"""

import atexit
import os
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from zoneinfo import ZoneInfo

# Throwaway files only, set before the app is imported
_tmp = tempfile.mkdtemp(prefix="bnm_admin_")
atexit.register(shutil.rmtree, _tmp, ignore_errors=True)
os.environ.update(
    DATABASE_URL=f"sqlite+aiosqlite:///{_tmp}/test.db",
    CHECKPOINTS_DB_PATH=f"{_tmp}/ckpt.db",
    DEMO_MODE="true",
    JWT_SECRET="t" * 48,
    WARM_UP="false",  # no startup calls to Gemini from the tests
    GOOGLE_API_KEY="test-key-not-real",  # the agent builds Gemini clients on import; no call is made
)

from fastapi.testclient import TestClient  # noqa: E402
from jose import jwt  # noqa: E402
from sqlalchemy import func, select, update  # noqa: E402

import database  # noqa: E402
import main  # noqa: E402
from demo import cleanup, limits  # noqa: E402
from errors import ApiError  # noqa: E402
from models import DemoSession, DemoUsage, DemoUsageLog, User  # noqa: E402
from repositories.demo_repo import DemoRepository  # noqa: E402

TOKEN = "admin-secret-for-tests"
NY = ZoneInfo("America/New_York")
_repo = DemoRepository()


class AdminDemoUsageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._c = TestClient(main.app)
        cls.client = cls._c.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls._c.__exit__(None, None, None)

    def setUp(self):
        env = patch.dict(os.environ, {
            "DEMO_MODE": "true", "ADMIN_TOKEN": TOKEN, "DEMO_STARTS_PER_IP_PER_HOUR": "2",
            "DEMO_MAX_QUESTIONS": "20", "DEMO_MAX_TOKENS_PER_USER": "100000",
            "DEMO_DAILY_TOKEN_BUDGET": "1000", "DEMO_USER_TTL_HOURS": "6",
        })
        env.start()
        self.addCleanup(env.stop)
        self.run_in_app(self._clear)

    # --- helpers ---

    def run_in_app(self, fn, *args):
        """Run an async function on the app's own event loop (the one the database is used on)."""
        return self.client.portal.call(fn, *args)

    @staticmethod
    async def _clear():
        async with database.async_session_maker() as s:
            for model in (DemoUsageLog, DemoUsage, DemoSession):
                await s.execute(model.__table__.delete())
            await s.execute(User.__table__.delete().where(User.email.endswith("@demo.local")))
            await s.commit()

    def start(self, ip: str):
        return self.client.post("/demo/start", json={}, headers={"X-Forwarded-For": ip})

    def start_ok(self, ip: str) -> str:
        r = self.start(ip)
        self.assertEqual(r.status_code, 200, r.text)
        return jwt.get_unverified_claims(r.json()["access_token"])["sub"]

    def admin(self, path="/admin/demo-usage", token=TOKEN):
        return self.client.get(path, headers={"X-Admin-Token": token} if token is not None else {})

    def count_tokens(self, user_id: str, tokens: int):
        async def go():
            async with database.async_session_maker() as s:
                await _repo.add_user_tokens(s, user_id, tokens)
                await _repo.add_daily_tokens(s, limits.today_key(), tokens)
        self.run_in_app(go)

    def ask(self, user_id: str):
        """What /query does before running the agent: the limit check (counts one question)."""
        return self.run_in_app(limits.check_query_allowed, user_id, "hi")

    # --- the token ---

    def test_missing_or_wrong_token_is_rejected(self):
        for token in (None, "", "wrong", TOKEN + "x", TOKEN[:-1]):
            r = self.admin(token=token)
            self.assertEqual(r.status_code, 401, (token, r.text))
            self.assertEqual(r.json()["code"], "invalid_admin_token")
        self.assertEqual(self.admin().status_code, 200)

    def test_endpoint_is_404_when_admin_token_is_unset(self):
        with patch.dict(os.environ, {"ADMIN_TOKEN": ""}):
            self.assertEqual(self.admin().status_code, 404)
            self.assertEqual(self.admin(token="").status_code, 404)
        env = dict(os.environ); env.pop("ADMIN_TOKEN")
        with patch.dict(os.environ, env, clear=True):
            self.assertEqual(self.admin().status_code, 404)

    # --- the numbers ---

    def test_counts_match_after_a_few_sessions(self):
        a1, a2 = self.start_ok("10.0.0.1"), self.start_ok("10.0.0.1")
        self.assertEqual(self.start("10.0.0.1").status_code, 429)  # the per-IP limit (2) refuses the third
        b1 = self.start_ok("10.0.0.2")

        self.ask(a1); self.ask(a1)
        self.count_tokens(a1, 500)
        with patch.dict(os.environ, {"DEMO_MAX_QUESTIONS": "1"}):  # a2: question cap
            self.ask(a2)
            with self.assertRaises(ApiError) as e:
                self.ask(a2)
            self.assertEqual(e.exception.code, "question_limit")
        with patch.dict(os.environ, {"DEMO_MAX_TOKENS_PER_USER": "100"}):  # b1: token cap
            self.count_tokens(b1, 150)
            with self.assertRaises(ApiError) as e:
                self.ask(b1)
            self.assertEqual(e.exception.code, "token_limit")
        b2 = self.start_ok("10.0.0.2")
        with patch.dict(os.environ, {"DEMO_DAILY_TOKEN_BUDGET": "600"}):  # b2: daily budget used up
            with self.assertRaises(ApiError) as e:
                self.ask(b2)
            self.assertEqual(e.exception.code, "daily_budget")

        r = self.admin()
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertEqual(body["starts"], 4)
        self.assertEqual(body["refused_starts"], 1)
        self.assertEqual(body["distinct_ips"], 2)
        self.assertEqual(body["sessions_total"], 5)
        by_ip = {}
        for s in body["sessions"]:
            by_ip.setdefault(s["ip"], []).append(s)
        self.assertEqual(len(by_ip["10.0.0.1"]), 3)
        self.assertEqual(len(by_ip["10.0.0.2"]), 2)
        got = {(s["ip"], s["questions"], s["tokens"], s["limit_hit"], s["refused"]) for s in body["sessions"]}
        self.assertEqual(got, {
            ("10.0.0.1", 2, 500, None, False),            # a1
            ("10.0.0.1", 1, 0, "question_limit", False),  # a2
            ("10.0.0.1", 0, 0, "demo_start_limit", True),  # the refused start
            ("10.0.0.2", 0, 150, "token_limit", False),   # b1
            ("10.0.0.2", 0, 0, "daily_budget", False),    # b2
        })
        # budget: 650 tokens were counted today, against DEMO_DAILY_TOKEN_BUDGET=1000
        budget = body["daily_budget"]
        self.assertEqual((budget["tokens_used"], budget["budget"], budget["tokens_left"]), (650, 1000, 350))
        # last 7 days: one line each, today first, today's line matches
        self.assertEqual(len(body["last_7_days"]), 7)
        today = body["last_7_days"][0]
        self.assertEqual(today["date"], body["date"])
        self.assertEqual((today["starts"], today["refused_starts"], today["distinct_ips"], today["tokens_used"], today["questions"]),
                         (4, 1, 2, 650, 3))
        self.assertTrue(all(line["starts"] == 0 for line in body["last_7_days"][1:]))

    def test_reset_time_is_midnight_in_new_york(self):
        budget = self.admin().json()["daily_budget"]
        reset = datetime.fromisoformat(budget["next_reset_at"])
        self.assertEqual(budget["reset_timezone"], "America/New_York")
        self.assertEqual(reset.astimezone(NY).timetz().replace(tzinfo=None).isoformat(), "00:00:00")
        now = datetime.now(timezone.utc)
        self.assertTrue(now < reset <= now + timedelta(hours=24, minutes=1))
        self.assertIn("America/New_York", budget["reset_note"])

    def test_date_parameter(self):
        self.start_ok("10.0.0.9")
        self.assertEqual(self.admin("/admin/demo-usage?date=2020-01-01").json()["starts"], 0)
        self.assertEqual(self.admin("/admin/demo-usage?date=2020-01-01").json()["date"], "2020-01-01")
        self.assertEqual(self.admin("/admin/demo-usage?date=not-a-date").status_code, 422)
        today = datetime.now(NY).date().isoformat()
        self.assertEqual(self.admin(f"/admin/demo-usage?date={today}").json()["starts"], 1)

    # --- keeping and deleting rows ---

    def test_rows_survive_demo_user_cleanup(self):
        user = self.start_ok("10.0.0.3")
        self.ask(user)
        self.count_tokens(user, 42)

        async def age_and_clean():
            async with database.async_session_maker() as s:  # the session started 7 hours ago
                await s.execute(update(DemoSession).values(created_at=datetime.utcnow() - timedelta(hours=7)))
                await s.commit()
            return await cleanup.run_cleanup()
        totals = self.run_in_app(age_and_clean)
        self.assertEqual(totals["users"], 1)

        async def counts():
            async with database.async_session_maker() as s:
                return [(await s.execute(select(func.count()).select_from(m))).scalar_one()
                        for m in (User, DemoUsage, DemoSession, DemoUsageLog)]
        users, usage, sessions, log = self.run_in_app(counts)
        self.assertEqual((usage, sessions, log), (0, 0, 1))  # the user's rows are gone, the log row is not
        row = self.admin().json()["sessions"][0]
        self.assertEqual((row["ip"], row["questions"], row["tokens"]), ("10.0.0.3", 1, 42))

    def test_rows_older_than_30_days_are_removed(self):
        now = datetime.now(timezone.utc).replace(tzinfo=None)

        async def add_and_clean():
            async with database.async_session_maker() as s:
                for days, ip in ((31, "old-1"), (45, "old-2"), (29, "recent")):
                    s.add(DemoUsageLog(user_id=None, started_at=now - timedelta(days=days), ip=ip))
                await s.commit()
            totals = await cleanup.run_cleanup()
            async with database.async_session_maker() as s:
                ips = (await s.execute(select(DemoUsageLog.ip))).scalars().all()
            return totals, sorted(ips)
        totals, ips = self.run_in_app(add_and_clean)
        self.assertEqual(totals["log_rows"], 2)
        self.assertEqual(ips, ["recent"])


if __name__ == "__main__":
    unittest.main()
