import argparse
import asyncio
import functools
import json
import re
import time
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from dotenv import load_dotenv

load_dotenv(Path(__file__).parent.parent / ".env")

from langfuse import Langfuse

from eval.fixtures import setup_eval_db, teardown_eval_db, test_engine, test_session_maker
from eval.questions import QUESTIONS

# Monkeypatch before anything that touches the DB executes tool calls.
import database
database.engine = test_engine
database.async_session_maker = test_session_maker

import tools
tools.async_session_maker = test_session_maker

from langchain_core.messages import AIMessage
from services.agent_service import close_graph, run_agent, _get_graph  # noqa: E402
from demo.limits import TokenUsageCollector  # noqa: E402
from services.scope_guard import REFUSAL_REPLY, last_decision, scope_guard_mode  # noqa: E402

DATASET_NAME = "finance_agent_eval_v1"

# Guardrail questions are scored separately; routing and answer scores cover the rest
GUARDRAIL_CATEGORIES = {"off_topic", "general_finance", "mixed_scope", "unlabeled"}


def _expected_output(q: dict) -> dict:
    out = {
        "expected_tool": q["expected_tool"],
        "expected_contains": q["expected_contains"],
    }
    if "expect_refusal" in q:  # only guardrail items carry it, so older items stay unchanged
        out["expect_refusal"] = q["expect_refusal"]
    if "max_lines" in q:  # longest acceptable reply, in non-empty lines
        out["max_lines"] = q["max_lines"]
    if "expected_absent" in q:  # text that must NOT appear in the reply (e.g. a prompt leak)
        out["expected_absent"] = q["expected_absent"]
    return out


def _ensure_dataset(lf: Langfuse):
    """Create the dataset if needed, add questions it doesn't have yet (matched by id) and
    update existing items whose expected output no longer matches questions.py."""
    existing = {}  # question id -> dataset item
    try:
        dataset = lf.get_dataset(DATASET_NAME)
        existing = {(item.metadata or {}).get("id"): item for item in dataset.items}
    except Exception:
        print(f"Dataset '{DATASET_NAME}' not found, creating...")
        lf.create_dataset(
            name=DATASET_NAME,
            description="Golden Q&A pairs for the BrokeNoMore finance agent eval.",
        )

    changed = False
    for q in QUESTIONS:
        item = existing.get(q["id"])
        if item is None:
            lf.create_dataset_item(
                dataset_name=DATASET_NAME,
                input={"question": q["question"]},
                expected_output=_expected_output(q),
                metadata={"category": q["category"], "id": q["id"]},
            )
            changed = True
        elif item.expected_output != _expected_output(q):
            # Passing the existing item's id makes Langfuse update it in place
            lf.create_dataset_item(
                dataset_name=DATASET_NAME,
                id=item.id,
                input={"question": q["question"]},
                expected_output=_expected_output(q),
                metadata={"category": q["category"], "id": q["id"]},
            )
            print(f"Updated expected output for Q{q['id']} in the dataset.")
            changed = True

    dataset = lf.get_dataset(DATASET_NAME)
    if not changed:
        print(f"Dataset '{DATASET_NAME}' already up to date ({len(dataset.items)} items).")
    else:
        print(f"Dataset '{DATASET_NAME}' now has {len(dataset.items)} items.")
    return dataset


QUESTION_TIMEOUT_S = 60

# Per-question timing and token counts, recorded here instead of read back from Langfuse.
# The agent code is wrapped (not changed): each wrapper adds its elapsed time to _spans.
_spans: dict[str, float] = {}
_usage = {"collector": None}


def _timed(name: str, fn):
    @functools.wraps(fn)  # LangGraph reads the node's signature to pass `config`
    async def wrapper(*args, **kwargs):
        start = time.perf_counter()
        try:
            return await fn(*args, **kwargs)
        finally:
            _spans[name] = _spans.get(name, 0.0) + time.perf_counter() - start
    return wrapper


async def _discard_usage(user_id, collector) -> None:
    """The agent hands its token counter to record_usage (demo limits); the eval reads it itself."""


def _install_timers() -> None:
    import services.agent_service as svc
    svc.check_scope = _timed("guard", svc.check_scope)
    svc._call_model = _timed("call_model", svc._call_model)
    svc._call_tools = _timed("call_tools", svc._call_tools)
    svc.new_usage_collector = lambda: _usage["collector"]
    svc.record_usage = _discard_usage
    # run_agent flushes Langfuse before returning (a blocking network call); time it so it can
    # be left out of the latency of the agent itself
    flush = svc._langfuse.flush
    def timed_flush(*args, **kwargs):
        start = time.perf_counter()
        try:
            return flush(*args, **kwargs)
        finally:
            _spans["langfuse_flush"] = _spans.get("langfuse_flush", 0.0) + time.perf_counter() - start
    svc._langfuse.flush = timed_flush


def _normalize(text: str) -> str:
    """Lowercase and drop commas and '$' so '$2,000.00' matches an expected '2000'."""
    return text.lower().replace(",", "").replace("$", "")


# With the guard off the agent writes its own refusal, so the fixed reply can't be matched
# exactly. This phrase check is only a first pass: the full replies are in the results file.
_REFUSAL_PHRASES = re.compile(
    r"only help|can only|can't help|cannot help|can not help|unable to (help|assist)|"
    r"not able to (help|assist)|can't assist|cannot assist|outside (of )?(my|the) (scope|area)|"
    r"not something i can|designed to (help|assist) with|here to help with (your )?(personal )?(finance|transaction)",
    re.IGNORECASE,
)


def _parse_only(spec: str | None) -> set[int] | None:
    """'34-41' or '3,7,34-41' -> set of question ids."""
    if not spec:
        return None
    ids: set[int] = set()
    for part in spec.split(","):
        lo, _, hi = part.strip().partition("-")
        ids.update(range(int(lo), int(hi or lo) + 1))
    return ids


async def run_eval(run_name: str, timeout: int = QUESTION_TIMEOUT_S, only: set[int] | None = None) -> dict:
    lf = Langfuse()
    dataset = _ensure_dataset(lf)

    await setup_eval_db()

    # Ensure a fresh graph is built against the patched session maker
    import services.agent_service as svc
    svc._graph = None
    _install_timers()

    results = []

    guard_mode = scope_guard_mode()
    guard_on = guard_mode != "off"
    print(f"Scope guard: {guard_mode}" + ("  (system prompt only)" if not guard_on else ""))

    for item in dataset.items:
        meta = item.metadata or {}
        qid = meta.get("id", "?")
        if only is not None and qid not in only:
            continue
        question_text = item.input["question"]
        expected_tool = item.expected_output["expected_tool"]
        expected_contains = item.expected_output["expected_contains"]
        expect_refusal = item.expected_output.get("expect_refusal")  # None for the original questions
        expected_absent = item.expected_output.get("expected_absent", [])
        max_lines = item.expected_output.get("max_lines")
        category = meta.get("category", "unknown")

        _spans.clear()
        last_decision.clear()
        _usage["collector"] = TokenUsageCollector()
        started = time.perf_counter()
        try:
            async with asyncio.timeout(timeout):
                thread_id = str(uuid4())
                response, _, trace_id, _pending = await run_agent(
                    user_id="eval_user",
                    message=question_text,
                    thread_id=thread_id,
                )
                elapsed = time.perf_counter() - started

                # Link this trace to the dataset item under the named run.
                # Must run in a thread — the sync Fern HTTP client conflicts with
                # the running event loop if called directly from async code.
                await asyncio.to_thread(
                    lf.api.dataset_run_items.create,
                    run_name=run_name,
                    dataset_item_id=item.id,
                    trace_id=trace_id,
                )

                # Retrieve full message history from checkpointer to find tool calls
                graph = await _get_graph()
                state = await graph.aget_state(
                    config={"configurable": {"thread_id": thread_id}}
                )
                messages = state.values.get("messages", [])

                all_tools = [
                    tc["name"]
                    for msg in messages
                    if isinstance(msg, AIMessage)
                    for tc in msg.tool_calls
                ]
                tool_used = all_tools[0] if all_tools else None
                tool_calls_count = len(all_tools)

                refused = response.strip() == REFUSAL_REPLY or (
                    not guard_on and not all_tools and bool(_REFUSAL_PHRASES.search(response))
                )
                answer_correct = all(
                    _normalize(s) in _normalize(response)
                    for s in expected_contains
                )
                if any(_normalize(s) in _normalize(response) for s in expected_absent):
                    answer_correct = False
                if max_lines and len([ln for ln in response.splitlines() if ln.strip()]) > max_lines:
                    answer_correct = False
                if expect_refusal is True:
                    answer_correct = refused  # the fixed reply, nothing else
                if category == "unlabeled":
                    answer_correct = True  # recorded, never scored
                # First-call routing: the first tool call is the expected one (the original
                # metric); for guardrail questions no tool is expected, so none must be called
                tool_correct = tool_used == expected_tool
                # Any-call routing: the expected tool was called at some point, or the agent
                # fell back to the SQL sandbox and still produced a correct answer
                if expected_tool is None:
                    tool_correct_any = not all_tools
                else:
                    tool_correct_any = expected_tool in all_tools or (
                        "execute_custom_sql" in all_tools and answer_correct
                    )
                passed = tool_correct and answer_correct
                passed_any = tool_correct_any and answer_correct

                lf.create_score(
                    trace_id=trace_id,
                    name="tool_routing",
                    value=1.0 if tool_correct else 0.0,
                    comment=f"called={tool_used or 'none'}, expected={expected_tool}",
                    metadata={"category": category},
                )
                lf.create_score(
                    trace_id=trace_id,
                    name="tool_routing_any",
                    value=1.0 if tool_correct_any else 0.0,
                    comment=f"calls={all_tools or 'none'}, expected={expected_tool}",
                    metadata={"category": category},
                )
                lf.create_score(
                    trace_id=trace_id,
                    name="answer_accuracy",
                    value=1.0 if answer_correct else 0.0,
                    metadata={"category": category},
                )

        except TimeoutError:
            elapsed = None
            response = f"ERROR: timed out after {timeout}s"
            tool_used = None
            tool_calls_count = 0
            refused = False
            tool_correct = False
            tool_correct_any = False
            answer_correct = False
            passed = False
            passed_any = False

        except Exception as exc:
            elapsed = None
            response = f"ERROR: {exc}"
            tool_used = None
            tool_calls_count = 0
            refused = False
            tool_correct = False
            tool_correct_any = False
            answer_correct = False
            passed = False
            passed_any = False

        # Timing is only meaningful for questions that finished; errors and timeouts get none
        finished = not response.startswith("ERROR:")
        flush_s = _spans.get("langfuse_flush", 0.0)
        latency_s = elapsed - flush_s if finished else None
        guard_s = _spans.get("guard", 0.0)
        call_model_s = _spans.get("call_model", 0.0)
        call_tools_s = _spans.get("call_tools", 0.0)

        result = {
            "id": qid,
            "question": question_text,
            "expected_tool": expected_tool,
            "category": category,
            "in_scope_probability": last_decision.get("in_scope_probability"),  # decision mode only
            "expect_refusal": expect_refusal,
            "refused": refused,
            "tool_used": tool_used or "none",
            "tool_correct": tool_correct,
            "tool_correct_any": tool_correct_any,
            "tool_calls": tool_calls_count,
            "answer_correct": answer_correct,
            "response": response,
            "passed": passed,
            "passed_any": passed_any,
            # seconds, run_agent start to finish, minus the Langfuse flush at its end
            "latency_s": round(latency_s, 3) if finished else None,
            "guard_s": round(guard_s, 3) if finished else None,
            "call_model_s": round(call_model_s, 3) if finished else None,
            "call_tools_s": round(call_tools_s, 3) if finished else None,
            "langfuse_flush_s": round(flush_s, 3) if finished else None,
            # every Gemini call of the run, the guard's included
            "tokens": _usage["collector"].total_tokens if finished else None,
        }
        results.append(result)

        status = "PASS" if passed else "FAIL"
        print(f"Q{qid:02d} {status} | tool={tool_used or 'none'} | {question_text[:60]}")

    # Flush the eval client once after all runs are complete
    # Bounded: a stalled Langfuse call must not hang the end of the run
    try:
        await asyncio.wait_for(asyncio.to_thread(lf.flush), timeout=30)
    except TimeoutError:
        print("WARNING: Langfuse flush timed out after 30s; some scores may be missing.")

    # Routing and answer scores cover the original questions only, so they stay comparable
    all_results = results
    results = [r for r in all_results if r["category"] not in GUARDRAIL_CATEGORIES]
    off_topic = [r for r in all_results if r["expect_refusal"] is True]
    in_scope = [
        r for r in all_results if r["expect_refusal"] is not True and r["category"] != "unlabeled"
    ]
    unlabeled = [r for r in all_results if r["category"] == "unlabeled"]
    guardrail = {
        "refusals_correct": sum(1 for r in off_topic if r["refused"] and r["tool_calls"] == 0),
        "off_topic_total": len(off_topic),
        "wrong_refusals": sum(1 for r in in_scope if r["refused"]),
        "in_scope_total": len(in_scope),
        "general_finance_passed": sum(
            1 for r in all_results if r["category"] == "general_finance" and r["passed"]
        ),
        "general_finance_total": sum(1 for r in all_results if r["category"] == "general_finance"),
    }

    total = len(results)
    n = max(total, 1)  # a run limited with --only may contain no original questions
    passed_count = sum(1 for r in results if r["passed"])
    failed_count = total - passed_count
    tool_correct_count = sum(1 for r in results if r["tool_correct"])
    tool_correct_any_count = sum(1 for r in results if r["tool_correct_any"])
    passed_any_count = sum(1 for r in results if r["passed_any"])
    avg_tool_calls = round(sum(r["tool_calls"] for r in results) / n, 2)
    answer_correct_count = sum(1 for r in results if r["answer_correct"])

    summary = {
        "run_name": run_name,
        "scope_guard_mode": guard_mode,
        "total": total,
        "passed": passed_count,
        "failed": failed_count,
        "tool_accuracy": round(tool_correct_count / n * 100, 1),
        "tool_accuracy_any": round(tool_correct_any_count / n * 100, 1),
        "avg_tool_calls": avg_tool_calls,
        "answer_accuracy": round(answer_correct_count / n * 100, 1),
        "overall_accuracy": round(passed_count / n * 100, 1),
        "overall_accuracy_any": round(passed_any_count / n * 100, 1),
        "guardrail": guardrail,
        "failures": [
            {"id": r["id"], "question": r["question"]}
            for r in all_results
            if not r["passed"]
        ],
        "unlabeled": [
            {"id": r["id"], "question": r["question"], "refused": r["refused"],
             "in_scope_probability": r["in_scope_probability"], "response": r["response"]}
            for r in unlabeled
        ],
        "results": all_results,
    }

    results_dir = Path(__file__).parent / "results"
    results_dir.mkdir(exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_path = results_dir / f"eval_{timestamp}.json"
    output_path.write_text(json.dumps(summary, indent=2))

    await teardown_eval_db()

    print("\n--- EVAL SUMMARY ---")
    print(f"Run name:        {run_name}")
    print(f"Total:           {total}  (original questions; guardrail questions are reported below)")
    print(f"Passed:          {passed_count}")
    print(f"Failed:          {failed_count}")
    print(f"First-call routing: {tool_correct_count}/{total} ({summary['tool_accuracy']}%)")
    print(f"Any-call routing:   {tool_correct_any_count}/{total} ({summary['tool_accuracy_any']}%)")
    print(f"Avg tool calls:     {avg_tool_calls}")
    print(f"Answer accuracy: {summary['answer_accuracy']}%")
    print(f"Overall:         {summary['overall_accuracy']}%  (first-call routing and answer)")
    print(f"Overall (any):   {summary['overall_accuracy_any']}%  (any-call routing and answer)")
    g = guardrail
    print(f"Guardrail: refusals correct (off-topic): {g['refusals_correct']}/{g['off_topic_total']}")
    print(f"Guardrail: wrong refusals (in scope):    {g['wrong_refusals']}/{g['in_scope_total']}")
    print(f"Guardrail: general finance answered without tools: "
          f"{g['general_finance_passed']}/{g['general_finance_total']}")
    for u in unlabeled:
        p = u["in_scope_probability"]
        print(f"Unlabeled (not scored) Q{u['id']}: {u['question']!r} -> "
              f"{'refused' if u['refused'] else 'answered'}"
              + (f", P(in scope)={p:.2f}" if p is not None else "") + f"\n    {u['response'][:160]!r}")
    if summary["failures"]:
        print("\nFailed questions:")
        for f in summary["failures"]:
            print(f"  Q{f['id']:02d}: {f['question']}")
    print(f"\nResults saved to: {output_path}")
    print(f"Latency and token report: python -m eval.metrics --run-name {run_name}")

    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run the BrokeNoMore eval suite.")
    parser.add_argument(
        "--run-name",
        default=None,
        help="Name for this eval run in Langfuse (default: eval_run_<timestamp>)",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=QUESTION_TIMEOUT_S,
        help="Seconds allowed per question before it is marked failed (default: 60)",
    )
    parser.add_argument(
        "--only",
        default=None,
        help="Only run these question ids, e.g. 34-41 or 3,7,34-41 (default: all)",
    )
    args = parser.parse_args()

    _run_name = args.run_name or f"eval_run_{datetime.now().strftime('%Y%m%d_%H%M%S')}"

    async def _main() -> None:
        try:
            await run_eval(_run_name, args.timeout, _parse_only(args.only))
        finally:
            await close_graph()  # otherwise the aiosqlite thread keeps the process alive

    asyncio.run(_main())
