"""A failed run leaves the thread as it was, so the next question and Try again start clean.
Gemini is replaced by a scripted fake; the graph, checkpoints and tools are real, on throwaway files.
Run from backend/: python -m unittest tests.test_thread_rollback -v"""

import atexit
import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

# Throwaway files only, set before the app is imported
_tmp = tempfile.mkdtemp(prefix="bnm_rollback_")
atexit.register(shutil.rmtree, _tmp, ignore_errors=True)
os.environ.update(
    DATABASE_URL=f"sqlite+aiosqlite:///{_tmp}/test.db",
    CHECKPOINTS_DB_PATH=f"{_tmp}/ckpt.db",
    DEMO_MODE="false",
    JWT_SECRET="t" * 48,
    GOOGLE_API_KEY="test-key-not-real",  # the agent builds Gemini clients on import; no call is made
)

from langchain_core.callbacks import BaseCallbackHandler  # noqa: E402
from langchain_core.messages import HumanMessage, ToolMessage  # noqa: E402

import services.agent_service as ag  # noqa: E402
from database import init_db  # noqa: E402
from llm.base import LLMResponse, ToolCall  # noqa: E402
from llm.gemini import GeminiProvider  # noqa: E402

USER = "rollback-user"
TOOL = ToolCall("get_recent_transactions", {"limit": 3})


class FakeGemini:
    """Plays a script of replies: text, a tool call, or an exception. Records what it was sent."""

    def __init__(self, *steps):
        self.steps = list(steps)
        self.histories: list[list[dict]] = []

    async def chat(self, provider, history, tools, system_prompt, allow_tool_calls=True, response_schema=None):
        self.histories.append(history)
        step = self.steps.pop(0)
        if isinstance(step, Exception):
            raise step
        if isinstance(step, ToolCall):
            return LLMResponse(text=None, tool_call=step)
        return LLMResponse(text=step, tool_call=None)


def _kinds(messages):
    return [type(m).__name__ for m in messages]


def _assert_well_formed(test, history):
    """What Gemini is sent must be a clean conversation: every tool call answered, and no two
    user messages in a row."""
    for i, turn in enumerate(history):
        if turn["role"] == "assistant" and "tool_call" in turn:
            test.assertEqual(history[i + 1]["role"], "tool", "tool call without a result")
        if i and turn["role"] == "user":
            test.assertNotEqual(history[i - 1]["role"], "user", "two user messages in a row")


class RollbackTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        await init_db()
        env = patch.dict(os.environ, {"SCOPE_GUARD": "off", "DEMO_MODE": "false"})
        env.start()
        self.addCleanup(env.stop)
        # No Langfuse traffic from tests
        lf = MagicMock()
        lf.start_as_current_observation.return_value.__enter__.return_value = SimpleNamespace(
            trace_id="t", id="i", update=lambda **kw: None
        )
        for p in (
            patch.object(ag, "_langfuse", lf),
            patch.object(ag, "LangfuseCallbackHandler", lambda **kw: BaseCallbackHandler()),
        ):
            p.start()
            self.addCleanup(p.stop)

    async def asyncTearDown(self):
        await ag.close_graph()

    def _script(self, *steps):
        fake = FakeGemini(*steps)

        async def chat(provider, *args, **kwargs):
            return await fake.chat(provider, *args, **kwargs)

        p = patch.object(GeminiProvider, "chat", chat)
        p.start()
        self.addCleanup(p.stop)
        return fake

    async def _messages(self, thread_id):
        graph = await ag._get_graph()
        snap = await graph.aget_state(ag._thread_config(thread_id))
        return snap.values.get("messages", []), snap

    async def _first_answer(self, thread_id):
        await ag.run_agent(USER, "first question", thread_id)
        messages, _ = await self._messages(thread_id)
        self.assertEqual(_kinds(messages), ["HumanMessage", "AIMessage", "ToolMessage", "AIMessage"])
        return messages

    # --- failure points in an existing thread ---

    async def test_model_fails_on_its_first_call(self):
        self._script(TOOL, "answer one", RuntimeError("gemini down"))
        before = await self._first_answer("t-first")
        with self.assertRaises(RuntimeError):
            await ag.run_agent(USER, "second question", "t-first")
        after, snap = await self._messages("t-first")
        self.assertEqual([m.id for m in after], [m.id for m in before])  # the same four messages
        self.assertEqual(snap.next, ())

    async def test_model_fails_after_a_tool_result(self):
        self._script("answer one", TOOL, RuntimeError("gemini down"))
        await ag.run_agent(USER, "q1", "t-after-tool")
        before, _ = await self._messages("t-after-tool")
        with self.assertRaises(RuntimeError):
            await ag.run_agent(USER, "q2", "t-after-tool")
        after, snap = await self._messages("t-after-tool")
        self.assertEqual([m.id for m in after], [m.id for m in before])  # no tool call, no result
        self.assertEqual(snap.next, ())

    async def test_tool_fails_before_its_result(self):
        self._script("answer one", TOOL)
        await ag.run_agent(USER, "q1", "t-in-tool")
        before, _ = await self._messages("t-in-tool")

        async def broken_tool(user_id, **kwargs):
            raise RuntimeError("database gone")

        with patch.dict(ag.TOOL_REGISTRY, {"get_recent_transactions": broken_tool}):
            with self.assertRaises(RuntimeError):
                await ag.run_agent(USER, "q2", "t-in-tool")
        after, snap = await self._messages("t-in-tool")
        self.assertEqual([m.id for m in after], [m.id for m in before])  # no tool call without a result
        self.assertEqual(snap.next, ())

    # --- what the user sees afterwards ---

    async def test_history_endpoint_data_is_unchanged_after_a_failure(self):
        self._script("answer one", RuntimeError("gemini down"))
        await ag.run_agent(USER, "q1", "t-history")
        shown = await ag.get_thread_history("t-history")
        with self.assertRaises(RuntimeError):
            await ag.run_agent(USER, "q2", "t-history")
        self.assertEqual(await ag.get_thread_history("t-history"), shown)

    async def test_try_again_and_the_next_question_work_and_see_a_clean_thread(self):
        for failing in ([RuntimeError("down")], [TOOL, RuntimeError("down")]):
            tid = f"t-retry-{len(failing)}"
            fake = self._script("answer one", *failing, "answer two", "answer three")
            await ag.run_agent(USER, "q1", tid)
            with self.assertRaises(RuntimeError):
                await ag.run_agent(USER, "q2", tid)
            # Try again: the same question, sent again
            text, *_ = await ag.run_agent(USER, "q2", tid)
            self.assertEqual(text, "answer two")
            text, *_ = await ag.run_agent(USER, "q3", tid)
            self.assertEqual(text, "answer three")
            for history in fake.histories:
                _assert_well_formed(self, history)
            messages, _ = await self._messages(tid)
            asked = [m.content for m in messages if isinstance(m, HumanMessage)]
            self.assertEqual(asked, ["q1", "q2", "q3"])  # q2 once, not twice

    async def test_failed_first_message_leaves_no_thread_behind(self):
        self._script(RuntimeError("down"), "fresh answer")
        with self.assertRaises(RuntimeError):
            await ag.run_agent(USER, "hello", "t-new")
        messages, snap = await self._messages("t-new")
        self.assertEqual(messages, [])
        text, *_ = await ag.run_agent(USER, "hello", "t-new")
        self.assertEqual(text, "fresh answer")

    async def test_other_threads_are_not_touched(self):
        self._script("a1", "b1", RuntimeError("down"))
        await ag.run_agent(USER, "qa", "t-a")
        await ag.run_agent(USER, "qb", "t-b")
        b_before, _ = await self._messages("t-b")
        with self.assertRaises(RuntimeError):
            await ag.run_agent(USER, "qa2", "t-a")
        b_after, _ = await self._messages("t-b")
        self.assertEqual([m.id for m in b_after], [m.id for m in b_before])

    async def test_a_resume_is_not_rolled_back(self):
        """A confirmation has already acted (the transaction may be saved), so a failed resume
        keeps its state: rolling back would ask the user to confirm the same transaction again."""
        add = ToolCall(
            "add_transaction",
            {"amount": 12, "transaction_type": "debit", "category": "Food & Dining",
             "description": "Lunch", "date": "2026-12-13"},
        )

        async def fake_add(user_id, **kwargs):
            return {"saved": True}

        self._script(add, RuntimeError("down after saving"))
        with patch.dict(ag.TOOL_REGISTRY, {"add_transaction": fake_add}):
            _, _, _, pending, _ = await ag.run_agent(USER, "add lunch", "t-resume")
            self.assertTrue(pending)
            with self.assertRaises(RuntimeError):
                await ag.resume_agent(USER, "t-resume", True)
        messages, _ = await self._messages("t-resume")
        self.assertIsInstance(messages[-1], ToolMessage)  # the saved result is kept


if __name__ == "__main__":
    unittest.main()
