"""The start-up warm-up never blocks or breaks the server, and never counts against anyone.
Gemini is replaced by fakes; nothing leaves the machine.
Run from backend/: python -m unittest tests.test_warmup -v"""

import asyncio
import atexit
import os
import shutil
import tempfile
import time
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

# Throwaway files only, set before the app is imported
_tmp = tempfile.mkdtemp(prefix="bnm_warmup_")
atexit.register(shutil.rmtree, _tmp, ignore_errors=True)
os.environ.update(
    DATABASE_URL=f"sqlite+aiosqlite:///{_tmp}/test.db",
    CHECKPOINTS_DB_PATH=f"{_tmp}/ckpt.db",
    DEMO_MODE="true",
    JWT_SECRET="t" * 48,
    DEMO_STARTS_PER_IP_PER_HOUR="100",
    WARM_UP="false",  # off for the other test modules; the tests below switch it on
    GOOGLE_API_KEY="test-key-not-real",  # the agent builds Gemini clients on import; no call is made
)

from fastapi.testclient import TestClient  # noqa: E402

import main  # noqa: E402
import services.scope_guard as scope_guard  # noqa: E402
from llm.gemini import GeminiProvider  # noqa: E402
from services import warmup  # noqa: E402


def _wait_for(predicate, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.02)
    return False


class WarmUpFunctionTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"SCOPE_GUARD": "decision"})
        env.start()
        self.addCleanup(env.stop)

    def test_sends_one_decision_check_and_one_agent_request(self):
        decision = AsyncMock()
        agent = AsyncMock()
        with patch.object(scope_guard, "_ask_decision", decision), patch.object(GeminiProvider, "warm_up", agent):
            asyncio.run(warmup.warm_up())
        decision.assert_awaited_once()
        self.assertIn("food", decision.await_args.args[0])  # a small in-scope question
        agent.assert_awaited_once()

    def test_no_guard_call_when_the_guard_is_off(self):
        decision = AsyncMock()
        with patch.dict(os.environ, {"SCOPE_GUARD": "off"}), \
             patch.object(scope_guard, "_ask_decision", decision), \
             patch.object(GeminiProvider, "warm_up", AsyncMock()):
            asyncio.run(warmup.warm_up())
        decision.assert_not_awaited()

    def test_is_not_traced_and_not_counted(self):
        """Not in Langfuse, and no token counter or usage row is touched."""
        langfuse_client = MagicMock()
        with patch("langfuse.get_client", langfuse_client), \
             patch.object(scope_guard, "_ask_decision", AsyncMock()), \
             patch.object(GeminiProvider, "warm_up", AsyncMock()), \
             patch("demo.limits.record_usage", AsyncMock()) as record, \
             patch("demo.limits.check_query_allowed", AsyncMock()) as check:
            asyncio.run(warmup.warm_up())
        langfuse_client.assert_not_called()
        record.assert_not_awaited()
        check.assert_not_awaited()

    def test_failures_only_log_warnings(self):
        with patch.object(scope_guard, "_ask_decision", AsyncMock(side_effect=RuntimeError("boom"))), \
             patch.object(GeminiProvider, "warm_up", AsyncMock(side_effect=TimeoutError("slow"))), \
             self.assertLogs("services.warmup", "WARNING") as logs:
            asyncio.run(warmup.warm_up())  # does not raise
        self.assertEqual(len(logs.records), 2)
        self.assertTrue(all(r.levelname == "WARNING" for r in logs.records))


class ProviderWarmUpTests(unittest.TestCase):
    def test_opens_the_connection_with_a_model_lookup_and_generates_nothing(self):
        provider = GeminiProvider()
        client = MagicMock()
        client.aio.models.get = AsyncMock()
        client.aio.models.generate_content = AsyncMock()
        provider._client = client
        asyncio.run(provider.warm_up())
        client.aio.models.get.assert_awaited_once_with(model=provider._model)
        client.aio.models.generate_content.assert_not_awaited()


class ServerStartTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"WARM_UP": "true", "SCOPE_GUARD": "decision", "DEMO_STARTS_PER_IP_PER_HOUR": "100"})
        env.start()
        self.addCleanup(env.stop)

    def test_server_starts_and_answers_when_the_warm_up_calls_fail(self):
        decision = AsyncMock(side_effect=RuntimeError("Gemini is down"))
        agent = AsyncMock(side_effect=RuntimeError("Gemini is down"))
        with patch.object(scope_guard, "_ask_decision", decision), \
             patch.object(GeminiProvider, "warm_up", agent), \
             self.assertLogs("services.warmup", "WARNING"), \
             TestClient(main.app) as client:
            self.assertTrue(_wait_for(lambda: decision.await_count and agent.await_count))
            self.assertEqual(client.get("/health").json(), {"status": "ok"})
        decision.assert_awaited_once()

    def test_start_up_does_not_wait_for_a_slow_warm_up(self):
        async def slow(*args, **kwargs):
            await asyncio.sleep(5)

        started = time.monotonic()
        with patch.object(scope_guard, "_ask_decision", slow), \
             patch.object(GeminiProvider, "warm_up", slow):
            with TestClient(main.app) as client:
                up_after = time.monotonic() - started
                self.assertEqual(client.get("/health").status_code, 200)
            shut_down_after = time.monotonic() - started
        self.assertLess(up_after, 2.5)
        self.assertLess(shut_down_after, 4.5)  # shutdown cancels the warm-up instead of waiting

    def test_warm_up_can_be_switched_off(self):
        decision = AsyncMock()
        with patch.dict(os.environ, {"WARM_UP": "false"}), \
             patch.object(scope_guard, "_ask_decision", decision), \
             patch.object(GeminiProvider, "warm_up", AsyncMock()), \
             TestClient(main.app):
            time.sleep(0.3)
        decision.assert_not_awaited()

    def test_demo_start_works_when_gemini_is_failing_and_never_calls_it(self):
        """/demo/start has nothing to warm up: it needs only the database, so a Gemini failure
        cannot affect it."""
        decision = AsyncMock(side_effect=RuntimeError("Gemini is down"))
        agent = AsyncMock(side_effect=RuntimeError("Gemini is down"))
        with patch.dict(os.environ, {"WARM_UP": "false"}), \
             patch.object(scope_guard, "_ask_decision", decision), \
             patch.object(GeminiProvider, "warm_up", agent), \
             TestClient(main.app) as client:
            r = client.post("/demo/start", json={})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertIn("access_token", r.json())
        decision.assert_not_awaited()
        agent.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
