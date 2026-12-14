"""What the agent model is sent is trimmed; the saved thread is not.
Gemini is replaced by a scripted fake; the graph, checkpoints and tools are real, on throwaway files.
Run from backend/: python -m unittest tests.test_context_trim -v"""

import atexit
import os
import shutil
import tempfile
import unittest
from datetime import date
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

# Throwaway files only, set before the app is imported
_tmp = tempfile.mkdtemp(prefix="bnm_trim_")
atexit.register(shutil.rmtree, _tmp, ignore_errors=True)
os.environ.update(
    DATABASE_URL=f"sqlite+aiosqlite:///{_tmp}/test.db",
    CHECKPOINTS_DB_PATH=f"{_tmp}/ckpt.db",
    DEMO_MODE="false",
    JWT_SECRET="t" * 48,
    GOOGLE_API_KEY="test-key-not-real",  # the agent builds Gemini clients on import; no call is made
)

from langchain_core.callbacks import BaseCallbackHandler  # noqa: E402
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage  # noqa: E402

import services.agent_service as ag  # noqa: E402
import services.scope_guard as sg  # noqa: E402
from database import init_db  # noqa: E402
from llm.base import LLMResponse, ToolCall  # noqa: E402
from llm.gemini import GeminiProvider  # noqa: E402
from services.context_trim import messages_for_model, trim_messages  # noqa: E402
from tools import get_recent_transactions  # noqa: E402

USER = "trim-user"
LOOKUP = ToolCall("get_recent_transactions", {"limit": 3})
ADD = ToolCall(
    "add_transaction",
    {
        "amount": 12, "transaction_type": "debit", "category": "Food & Dining",
        "description": "Chipotle", "date": date.today().isoformat(), "source": "Demo Credit Card",
    },
)


# --- Pure trimming, on hand-built messages -----------------------------------------------------

def _turn(n: int, with_tool: bool = True, answered: bool = True) -> list:
    """One user turn: question n, an optional tool call with its result, and an answer."""
    messages = [HumanMessage(content=f"q{n}", id=f"h{n}")]
    if with_tool:
        call_id = f"c{n}"
        messages.append(AIMessage(content="", id=f"t{n}", tool_calls=[
            {"name": "get_recent_transactions", "args": {}, "id": call_id, "type": "tool_call"}]))
        messages.append(ToolMessage(content='{"rows": []}', name="get_recent_transactions",
                                    tool_call_id=call_id, id=f"r{n}"))
    if answered:
        messages.append(AIMessage(content=f"a{n}", id=f"a{n}"))
    return messages


def _ids(messages):
    return [m.id for m in messages]


def _dangling(messages) -> list[str]:
    """Tool calls with no result, and results with no call."""
    calls = {tc["id"] for m in messages if isinstance(m, AIMessage) for tc in m.tool_calls}
    results = {m.tool_call_id for m in messages if isinstance(m, ToolMessage)}
    return sorted(calls ^ results)


class TrimMessagesTests(unittest.TestCase):
    def test_last_two_turns_stay_whole_and_older_turns_keep_question_and_answer(self):
        thread = [m for n in range(1, 5) for m in _turn(n)]
        trimmed = trim_messages(thread, full_turns=2, max_turns=6)
        self.assertEqual(
            _ids(trimmed),
            ["h1", "a1", "h2", "a2",                 # older: question and answer only
             "h3", "t3", "r3", "a3",                 # last two turns: everything
             "h4", "t4", "r4", "a4"],
        )

    def test_no_tool_call_is_left_without_its_result(self):
        for turns in range(1, 10):
            for full in (1, 2, 3):
                thread = [m for n in range(1, turns + 1) for m in _turn(n)]
                self.assertEqual(_dangling(trim_messages(thread, full, 6)), [], f"{turns} turns, full={full}")

    def test_at_most_max_turns_user_turns(self):
        thread = [m for n in range(1, 10) for m in _turn(n)]
        trimmed = trim_messages(thread, full_turns=2, max_turns=6)
        questions = [m.content for m in trimmed if isinstance(m, HumanMessage)]
        self.assertEqual(questions, ["q4", "q5", "q6", "q7", "q8", "q9"])

    def test_the_input_list_is_not_changed(self):
        thread = [m for n in range(1, 8) for m in _turn(n)]
        before = list(thread)
        trim_messages(thread, 2, 6)
        self.assertEqual(thread, before)

    def test_a_pending_tool_call_in_the_current_turn_is_kept(self):
        # Paused at the add_transaction confirmation: the call has no result yet, on purpose
        pending = [HumanMessage(content="add lunch", id="h9"), AIMessage(content="", id="t9", tool_calls=[
            {"name": "add_transaction", "args": {}, "id": "c9", "type": "tool_call"}])]
        thread = [m for n in range(1, 8) for m in _turn(n)] + pending
        trimmed = trim_messages(thread, 2, 6)
        self.assertEqual(_ids(trimmed)[-2:], ["h9", "t9"])
        self.assertEqual(_dangling(trimmed), ["c9"])  # only the pending one

    def test_an_older_turn_with_no_answer_is_dropped_whole(self):
        # Otherwise two user messages would be in a row
        thread = _turn(1) + _turn(2, answered=False) + _turn(3) + _turn(4)
        trimmed = trim_messages(thread, 2, 6)
        self.assertEqual(_ids(trimmed)[:2], ["h1", "a1"])
        self.assertNotIn("h2", _ids(trimmed))

    def test_short_threads_are_sent_as_they_are(self):
        thread = _turn(1) + _turn(2)
        self.assertEqual(_ids(trim_messages(thread, 2, 6)), _ids(thread))

    def test_trimming_off_sends_everything(self):
        thread = [m for n in range(1, 9) for m in _turn(n)]
        with patch.dict(os.environ, {"AGENT_TRIM_HISTORY": "false"}):
            self.assertEqual(_ids(messages_for_model(thread)), _ids(thread))
        with patch.dict(os.environ, {"AGENT_TRIM_HISTORY": "true"}):
            self.assertLess(len(messages_for_model(thread)), len(thread))

    def test_limits_come_from_the_settings(self):
        thread = [m for n in range(1, 8) for m in _turn(n)]
        with patch.dict(os.environ, {"AGENT_FULL_TURNS": "1", "AGENT_MAX_TURNS": "3"}):
            trimmed = messages_for_model(thread)
        self.assertEqual(_ids(trimmed), ["h5", "a5", "h6", "a6", "h7", "t7", "r7", "a7"])


# --- Through the real graph --------------------------------------------------------------------

class FakeGemini:
    """Plays a script of replies (text or a tool call) and records the history it was sent."""

    def __init__(self, *steps):
        self.steps = list(steps)
        self.histories: list[list[dict]] = []

    async def chat(self, provider, history, tools, system_prompt, allow_tool_calls=True, response_schema=None):
        self.histories.append(history)
        step = self.steps.pop(0)
        if isinstance(step, ToolCall):
            return LLMResponse(text=None, tool_call=step)
        return LLMResponse(text=step, tool_call=None)


def _shape(history: list[dict]) -> list[str]:
    out = []
    for turn in history:
        if turn["role"] == "assistant" and "tool_call" in turn:
            out.append("call:" + turn["tool_call"]["name"])
        elif turn["role"] == "tool":
            out.append("result")
        else:
            out.append(f"{turn['role']}:{turn['content']}")
    return out


class TrimThroughTheGraphTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        await init_db()
        env = patch.dict(os.environ, {"SCOPE_GUARD": "off", "DEMO_MODE": "false",
                                      "AGENT_TRIM_HISTORY": "true", "AGENT_FULL_TURNS": "2", "AGENT_MAX_TURNS": "6"})
        env.start()
        self.addCleanup(env.stop)
        lf = MagicMock()  # no Langfuse traffic from tests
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

    async def _saved(self, thread_id):
        graph = await ag._get_graph()
        return (await graph.aget_state(ag._thread_config(thread_id))).values.get("messages", [])

    async def _ask_many(self, thread_id, count):
        for n in range(1, count + 1):
            await ag.run_agent(USER, f"q{n}", thread_id)

    async def test_the_model_is_sent_a_trimmed_thread_and_the_saved_thread_is_whole(self):
        steps = [s for n in range(1, 5) for s in (LOOKUP, f"a{n}")]
        fake = self._script(*steps)
        await self._ask_many("t-trim", 4)

        # q4's first model call: q1 and q2 reduced, q3 whole, q4 as asked
        self.assertEqual(
            _shape(fake.histories[6]),
            ["user:q1", "assistant:a1", "user:q2", "assistant:a2",
             "user:q3", "call:get_recent_transactions", "result", "assistant:a3", "user:q4"],
        )
        # its second call (after the tool result) keeps q4's own call and result
        self.assertEqual(_shape(fake.histories[7])[-3:], ["user:q4", "call:get_recent_transactions", "result"])
        for history in fake.histories:  # nothing ever sent has a call without its result
            for i, turn in enumerate(history):
                if turn["role"] == "assistant" and "tool_call" in turn:
                    self.assertEqual(history[i + 1]["role"], "tool")

        saved = await self._saved("t-trim")
        self.assertEqual(len(saved), 16)  # 4 turns of question, call, result, answer: nothing removed
        self.assertEqual(sum(isinstance(m, ToolMessage) for m in saved), 4)

    async def test_saved_history_and_answers_are_the_same_with_trimming_on_and_off(self):
        steps = [s for n in range(1, 8) for s in (LOOKUP, f"a{n}")]
        histories = {}
        for setting in ("true", "false"):
            self._script(*steps)
            with patch.dict(os.environ, {"AGENT_TRIM_HISTORY": setting}):
                await self._ask_many(f"t-{setting}", 7)
            histories[setting] = await ag.get_thread_history(f"t-{setting}")
        self.assertEqual(histories["true"], histories["false"])

    async def test_only_the_last_six_turns_are_sent(self):
        steps = [s for n in range(1, 9) for s in (LOOKUP, f"a{n}")]
        fake = self._script(*steps)
        await self._ask_many("t-six", 8)
        sent = [t["content"] for t in fake.histories[14] if t["role"] == "user"]  # q8's first call
        self.assertEqual(sent, ["q3", "q4", "q5", "q6", "q7", "q8"])
        self.assertEqual(len(await self._saved("t-six")), 32)

    async def test_trimming_off_sends_the_whole_thread(self):
        steps = [s for n in range(1, 5) for s in (LOOKUP, f"a{n}")]
        fake = self._script(*steps)
        with patch.dict(os.environ, {"AGENT_TRIM_HISTORY": "false"}):
            await self._ask_many("t-off", 4)
        self.assertEqual(len(fake.histories[6]), 13)  # q1..q3 whole (4 each) plus q4
        self.assertEqual(_shape(fake.histories[6]).count("result"), 3)

    async def test_confirm_and_resume_work_with_older_turns_trimmed(self):
        steps = [s for n in range(1, 8) for s in (LOOKUP, f"a{n}")] + [ADD, "Added it."]
        fake = self._script(*steps)
        await self._ask_many("t-confirm", 7)

        _, _, _, pending, _ = await ag.run_agent(USER, "add lunch at Chipotle", "t-confirm")
        self.assertEqual(pending[0]["description"], "Chipotle")  # paused, waiting for the user
        saved = await self._saved("t-confirm")
        self.assertTrue(saved[-1].tool_calls and saved[-1].tool_calls[0]["name"] == "add_transaction")
        # the call that proposed it was sent a trimmed thread: 6 turns at most
        self.assertEqual(sum(t["role"] == "user" for t in fake.histories[14]), 6)

        text, _, _, pending, _ = await ag.resume_agent(USER, "t-confirm", True)
        self.assertEqual((text, pending), ("Added it.", None))
        # after confirming, the model sees the pending call and its result
        self.assertEqual(_shape(fake.histories[15])[-3:], ["user:add lunch at Chipotle", "call:add_transaction", "result"])
        rows = await get_recent_transactions(USER, limit=5)
        self.assertEqual([r["description"] for r in rows["transactions"]], ["Chipotle"])  # saved once

    async def test_a_cancelled_confirmation_still_works(self):
        fake = self._script(LOOKUP, "a1", LOOKUP, "a2", LOOKUP, "a3", ADD, "Okay, not saved.")
        await self._ask_many("t-cancel", 3)
        await ag.run_agent(USER, "add lunch", "t-cancel")
        text, *_ = await ag.resume_agent(USER, "t-cancel", False)
        self.assertEqual(text, "Okay, not saved.")
        self.assertEqual(_shape(fake.histories[-1])[-1], "result")


# --- The finance-only guard ---------------------------------------------------------------------

def _guard_thread():
    """Two earlier turns (the first with a tool call and result), then the newest question."""
    return [
        HumanMessage(content="EARLIER-QUESTION-1"),
        AIMessage(content="", tool_calls=[{"name": "get_top_merchants", "args": {"secret_arg": 1}, "id": "c1", "type": "tool_call"}]),
        ToolMessage(content='{"rows": "TOOL-RESULT-ROWS"}', name="get_top_merchants", tool_call_id="c1"),
        AIMessage(content="EARLIER-ANSWER-1 " + "x" * 600),
        HumanMessage(content="EARLIER-QUESTION-2"),
        AIMessage(content="EARLIER-ANSWER-2"),
        HumanMessage(content="LATEST-QUESTION"),
    ]


class GuardTranscriptTests(unittest.IsolatedAsyncioTestCase):
    def test_the_guard_reads_earlier_turns_as_text_and_the_newest_message(self):
        text = sg._transcript(_guard_thread())
        for part in ("EARLIER-QUESTION-1", "EARLIER-ANSWER-1", "EARLIER-QUESTION-2", "EARLIER-ANSWER-2", "LATEST-QUESTION"):
            self.assertIn(part, text)
        self.assertLess(text.index("EARLIER-QUESTION-1"), text.index("EARLIER-ANSWER-2"))
        self.assertTrue(text.rstrip().endswith(">>>"))
        self.assertIn("LATEST-QUESTION", text.split("Latest user message:")[1])

    def test_the_guard_never_sees_tool_calls_or_results(self):
        text = sg._transcript(_guard_thread())
        for leaked in ("TOOL-RESULT-ROWS", "get_top_merchants", "secret_arg", "tool_call", "rows"):
            self.assertNotIn(leaked, text)

    def test_each_earlier_answer_is_cut_to_500_characters(self):
        text = sg._transcript(_guard_thread())
        answer = next(line for line in text.splitlines() if line.startswith("Assistant: EARLIER-ANSWER-1"))
        self.assertEqual(len(answer), len("Assistant: ") + 500)
        # the newest message is not cut that short
        long_latest = _guard_thread()[:-1] + [HumanMessage(content="y" * 1500)]
        self.assertIn("y" * 1500, sg._transcript(long_latest))

    def test_the_guard_gets_the_same_turn_window_as_the_agent(self):
        thread = [m for n in range(1, 10) for m in _turn(n)] + [HumanMessage(content="newest")]
        text = sg._transcript(thread)
        self.assertNotIn("q3", text)            # beyond AGENT_MAX_TURNS (6 turns, counting the newest)
        self.assertIn("q5", text)
        self.assertIn("a9", text)
        with patch.dict(os.environ, {"AGENT_MAX_TURNS": "3", "AGENT_FULL_TURNS": "1"}):
            small = sg._transcript(thread)
        self.assertNotIn("q6", small)
        self.assertIn("q8", small)

    def test_a_new_thread_has_no_earlier_messages(self):
        text = sg._transcript([HumanMessage(content="hello")])
        self.assertIn("(none)", text)
        self.assertIn("hello", text)

    async def test_the_decision_call_input_has_no_tool_traffic(self):
        sent = {}

        async def create(**kwargs):
            sent.update(kwargs)
            return SimpleNamespace(
                answers={"in_scope": SimpleNamespace(noul=0.9)}, usage=SimpleNamespace(total_tokens=10)
            )

        client = SimpleNamespace(aio=SimpleNamespace(decisions=SimpleNamespace(create=create)))
        with patch.dict(os.environ, {"SCOPE_GUARD": "decision"}), patch.object(sg, "_get_decision_client", lambda: client):
            allowed = await sg.check_scope(_guard_thread(), {"callbacks": []})
        self.assertTrue(allowed)
        self.assertIn("LATEST-QUESTION", sent["input"])
        self.assertIn("EARLIER-ANSWER-2", sent["input"])
        self.assertNotIn("TOOL-RESULT-ROWS", sent["input"])
        self.assertNotIn("get_top_merchants", sent["input"])


class DefaultsTests(unittest.TestCase):
    def test_defaults_are_three_full_turns_and_six_in_all(self):
        with patch.dict(os.environ):
            for name in ("AGENT_FULL_TURNS", "AGENT_MAX_TURNS", "AGENT_TRIM_HISTORY"):
                os.environ.pop(name, None)
            from services.context_trim import trim_enabled, trim_limits
            self.assertEqual(trim_limits(), (3, 6))
            self.assertTrue(trim_enabled())


if __name__ == "__main__":
    unittest.main()
