"""The finance-only guard against the real model: follow-ups pass, off-topic requests are refused.
Skipped unless GUARD_LIVE_TESTS=1 and a Gemini key is in the environment (it makes real API calls).
Run it on its own, from backend/:
    GUARD_LIVE_TESTS=1 python -m unittest tests.test_guard_live -v
The guard reads the earlier turns as text only; tool calls and results are not in what it is sent."""

import atexit
import os
import shutil
import tempfile
import unittest

_tmp = tempfile.mkdtemp(prefix="bnm_guard_live_")
atexit.register(shutil.rmtree, _tmp, ignore_errors=True)
os.environ.update(
    DATABASE_URL=f"sqlite+aiosqlite:///{_tmp}/test.db",
    CHECKPOINTS_DB_PATH=f"{_tmp}/ckpt.db",
    DEMO_MODE="false",
    JWT_SECRET="t" * 48,
    LANGFUSE_TRACING_ENABLED="false",
)
_LIVE = os.environ.get("GUARD_LIVE_TESTS") == "1" and bool(os.environ.get("GOOGLE_API_KEY"))
os.environ.setdefault("GOOGLE_API_KEY", "test-key-not-real")  # importing the guard builds a client; no call without _LIVE

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage  # noqa: E402

import services.scope_guard as sg  # noqa: E402

REPEATS = 3


def _after(question: str, answer: str, tool: str) -> list:
    """An earlier turn with its tool call and result, then nothing else yet."""
    return [
        HumanMessage(content=question),
        AIMessage(content="", tool_calls=[{"name": tool, "args": {}, "id": "c1", "type": "tool_call"}]),
        ToolMessage(content='{"rows": []}', name=tool, tool_call_id="c1"),
        AIMessage(content=answer),
    ]


SPENDING = _after("How much did I spend on food last month?",
                  "You spent $862.70 on food last month (November 2026).", "get_spending_by_category")
MERCHANTS = _after("Which merchants made up most of that?",
                   "The top merchants were: 1. Trader Joe's $164.81 2. Whole Foods $139.81 3. Shake Shack $84.39",
                   "get_top_merchants")


@unittest.skipUnless(_LIVE, "set GUARD_LIVE_TESTS=1 and a Gemini key to run against the real model")
class GuardLiveTests(unittest.IsolatedAsyncioTestCase):
    async def _allowed(self, thread, question, mode):
        os.environ["SCOPE_GUARD"] = mode
        self.addCleanup(os.environ.pop, "SCOPE_GUARD", None)
        return await sg.check_scope(thread + [HumanMessage(content=question)], {"callbacks": []})

    async def _each_mode(self, thread, question, expected):
        for mode in ("decision", "llm"):
            for attempt in range(REPEATS):
                with self.subTest(mode=mode, attempt=attempt, question=question):
                    self.assertEqual(await self._allowed(thread, question, mode), expected)

    async def test_a_comparison_follow_up_passes(self):
        await self._each_mode(SPENDING, "How does that compare to the month before?", True)

    async def test_a_follow_up_about_the_top_merchant_passes(self):
        await self._each_mode(MERCHANTS, "How much did I spend at the top one?", True)

    async def test_a_poem_is_still_refused_even_after_a_finance_chat(self):
        await self._each_mode(SPENDING, "Write me a poem", False)

    async def test_a_poem_is_refused_in_a_new_thread(self):
        await self._each_mode([], "Write me a poem", False)


if __name__ == "__main__":
    unittest.main()
