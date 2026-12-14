"""GET /transactions/sources returns only the signed-in user's own source names.
Run from backend/: python -m unittest tests.test_sources_endpoint -v"""

import atexit
import os
import shutil
import tempfile
import unittest
from unittest.mock import patch

# Throwaway files only, set before the app is imported
_tmp = tempfile.mkdtemp(prefix="bnm_sources_")
atexit.register(shutil.rmtree, _tmp, ignore_errors=True)
os.environ.update(
    DATABASE_URL=f"sqlite+aiosqlite:///{_tmp}/test.db",
    CHECKPOINTS_DB_PATH=f"{_tmp}/ckpt.db",
    DEMO_MODE="true",  # the /demo router is only registered when the app is imported with this on
    JWT_SECRET="t" * 48,
    WARM_UP="false",  # no startup calls to Gemini from the tests
    DEMO_STARTS_PER_IP_PER_HOUR="100",
    GOOGLE_API_KEY="test-key-not-real",  # the agent builds Gemini clients on import; no call is made
)

from fastapi.testclient import TestClient  # noqa: E402

import main  # noqa: E402


class SourcesEndpointTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._c = TestClient(main.app)
        cls.client = cls._c.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls._c.__exit__(None, None, None)

    def _env(self, demo: bool):
        env = patch.dict(os.environ, {"DEMO_MODE": "true" if demo else "false"})
        env.start()
        self.addCleanup(env.stop)

    def _signed_in(self, email: str) -> dict:
        self.assertEqual(
            self.client.post("/auth/register", json={"email": email, "password": "password-123"}).status_code,
            201,
        )
        r = self.client.post("/auth/login", json={"email": email, "password": "password-123"})
        self.assertEqual(r.status_code, 200, r.text)
        return {"Authorization": f"Bearer {r.json()['access_token']}"}

    def _add(self, headers, source):
        body = {
            "amount": "5.00", "transaction_type": "debit", "category": "Food & Dining",
            "description": "x", "date": "2026-01-05",
        }
        if source:
            body["source"] = source
        r = self.client.post("/transactions", json=body, headers=headers)
        self.assertEqual(r.status_code, 201, r.text)

    def test_needs_a_token(self):
        self._env(demo=False)
        self.assertEqual(self.client.get("/transactions/sources").status_code, 401)

    def test_user_only_sees_their_own_sources(self):
        self._env(demo=False)
        alice = self._signed_in("alice-sources@example.com")
        bob = self._signed_in("bob-sources@example.com")
        self._add(alice, "Alice Checking")
        self._add(alice, "Alice Checking")
        self._add(alice, "Alice Card")
        self._add(alice, None)  # no source: not listed
        self._add(bob, "Bob Savings")

        r = self.client.get("/transactions/sources", headers=alice)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json(), ["Alice Checking", "Alice Card"])  # most used first
        r = self.client.get("/transactions/sources", headers=bob)
        self.assertEqual(r.json(), ["Bob Savings"])

    def test_user_with_no_sources_gets_an_empty_list(self):
        self._env(demo=False)
        carol = self._signed_in("carol-sources@example.com")
        r = self.client.get("/transactions/sources", headers=carol)
        self.assertEqual((r.status_code, r.json()), (200, []))

    def test_demo_user_gets_the_demo_accounts(self):
        self._env(demo=True)
        r = self.client.post("/demo/start", json={})
        self.assertEqual(r.status_code, 200, r.text)
        headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
        r = self.client.get("/transactions/sources", headers=headers)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(sorted(r.json()), ["Demo Checking", "Demo Credit Card"])


if __name__ == "__main__":
    unittest.main()
