import asyncio
import json
import logging
import os
from datetime import date
from typing import Literal

import aiosqlite
from fastapi import HTTPException, status
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.errors import GraphRecursionError
from langgraph.graph import END, StateGraph
from langgraph.graph.message import MessagesState
from langgraph.types import Command, interrupt
from langfuse import Langfuse
from langfuse.langchain import CallbackHandler as LangfuseCallbackHandler
from langfuse.types import TraceContext

from pydantic import ValidationError

from demo.limits import new_usage_collector, record_usage
from llm.gemini_chat_model import GeminiChatModel
from schemas import TransactionInput
from services.context_trim import messages_for_model
from services.tool_trace import extract_tool_calls, last_turn
from services.scope_guard import REFUSAL_REPLY, SCOPE_RULE, check_scope, scope_guard_mode
from services.user_today import user_today
from tools import (
    TOOL_DEFINITIONS,
    load_user_sources,
    tool_definitions_for,
    add_transaction,
    execute_custom_sql,
    get_category_trend,
    get_monthly_summary,
    get_recent_transactions,
    get_spending_by_category,
    get_spending_by_source,
    get_top_merchants,
    validate_new_transaction,
    validation_error_message,
)

SYSTEM_PROMPT = (
    "You are a personal finance assistant. You have access to tools that query "
    "the user's real transaction data. Use tools whenever the question relates to "
    "the user's actual spending, transactions, categories, or financial history. "
    "Respond conversationally and helpfully. "
    "The user's transactions can span several years. Do not assume a year: only "
    "filter by date when the user names a period, and otherwise query across all dates. "
    "When no period is named, \"total\", \"all\" or \"overall\" means all time; only use the "
    "current month when the user asks about this month. "
    "Once a tool result answers the question, answer immediately instead of re-verifying it. "
    "Never ask the user for their user ID — it is handled automatically. "
    "Always call a tool before answering any financial question; never answer from memory. "
    "The one exception is a general personal finance question that does not involve the user's "
    "own data (for example how a Roth IRA works): answer it directly, without tools. "
    "Prefer the specific tools (get_spending_by_category, get_monthly_summary, "
    "get_top_merchants, get_recent_transactions, get_category_trend, get_spending_by_source) "
    "whenever they can answer the question. Only use execute_custom_sql for questions "
    "that require custom filtering or grouping not covered by the other tools. "
    "When the user asks you to add or record a transaction, call add_transaction; "
    "the user is asked to confirm before anything is saved. "
    + SCOPE_RULE
)


def _system_prompt(today: date | None = None) -> str:
    """The static prompt plus today's date, so 'today' and 'yesterday' can be resolved.
    `today` is the user's own date for this request; without it, the server's date."""
    return f"{SYSTEM_PROMPT} Today's date is {(today or date.today()).isoformat()}."


def _today_from_config(config: RunnableConfig) -> date | None:
    value = (config.get("configurable") or {}).get("today")
    return date.fromisoformat(value) if value else None


TOOL_REGISTRY = {
    "get_spending_by_category": get_spending_by_category,
    "get_monthly_summary": get_monthly_summary,
    "get_top_merchants": get_top_merchants,
    "get_recent_transactions": get_recent_transactions,
    "get_category_trend": get_category_trend,
    "get_spending_by_source": get_spending_by_source,
    "execute_custom_sql": execute_custom_sql,
    "add_transaction": add_transaction,
}

_FALLBACK = (
    "I wasn't able to retrieve that information, please try rephrasing your question."
)
_PENDING_TEXT = "Please confirm or cancel before I save this."

logger = logging.getLogger("brokenomore.agent")

_model = GeminiChatModel(system_prompt=SYSTEM_PROMPT).bind_tools(TOOL_DEFINITIONS)
_graph = None
_db_conn = None
_langfuse = Langfuse()
_CHECKPOINTS_DB = os.getenv("CHECKPOINTS_DB_PATH", "checkpoints.db")


def _should_continue(state: MessagesState) -> str:
    last = state["messages"][-1]
    if isinstance(last, AIMessage) and last.tool_calls:
        return "call_tools"
    return END


async def _guard(state: MessagesState, config: RunnableConfig) -> Command[Literal["call_model", "__end__"]]:
    """Entry node: off-topic messages get the fixed reply and the run ends before the agent.
    Resuming a paused confirmation re-enters call_tools directly, so it never passes through here."""
    if scope_guard_mode() == "off" or await check_scope(state["messages"], config):
        return Command(goto="call_model")
    return Command(goto=END, update={"messages": [AIMessage(content=REFUSAL_REPLY)]})


async def _call_model(state: MessagesState, config: RunnableConfig) -> dict:
    # add_transaction's `source` lists this user's own accounts; other tools are unchanged
    tools = tool_definitions_for((config.get("configurable") or {}).get("sources"))
    model = _model.model_copy(
        update={"system_prompt": _system_prompt(_today_from_config(config)), "tool_definitions": tools}
    )
    # The saved thread is untouched; only what this call sends is trimmed (services/context_trim.py)
    response = await model.ainvoke(messages_for_model(state["messages"]), config=config)
    return {"messages": [response]}


def _pending_payload(t: TransactionInput) -> dict:
    """JSON-safe description of a proposed transaction (it is stored in the checkpoint)."""
    return {
        "amount": f"{t.amount:.2f}",
        "transaction_type": t.transaction_type,
        "category": t.category,
        "description": t.description,
        "date": t.date.isoformat(),
        "source": t.source,
    }


async def _call_tools(state: MessagesState, config: RunnableConfig) -> dict:
    user_id = config["configurable"]["user_id"]
    last = state["messages"][-1]

    # LangGraph re-runs this node from the top when it resumes after interrupt(), so
    # everything before the interrupt must be side-effect free: validation only.
    proposals: list[dict] = []
    invalid: dict[str, str] = {}
    for tc in last.tool_calls:
        if tc["name"] != "add_transaction":
            continue
        args = {k: v for k, v in tc["args"].items() if k != "user_id"}
        try:
            proposals.append(_pending_payload(validate_new_transaction(args)))
        except ValidationError as exc:
            invalid[tc["id"]] = validation_error_message(exc)

    approved = True
    if proposals:
        decision = interrupt({"pending_transactions": proposals})
        approved = isinstance(decision, dict) and decision.get("approved") is True

    tool_messages = []
    for tc in last.tool_calls:
        fn = TOOL_REGISTRY.get(tc["name"])
        if fn is None:
            result = {"error": f"Unknown tool: {tc['name']}"}
        elif tc["name"] == "add_transaction" and tc["id"] in invalid:
            result = {"error": invalid[tc["id"]]}
        elif tc["name"] == "add_transaction" and not approved:
            result = {"cancelled": True, "message": "The user cancelled. Nothing was saved."}
        else:
            # user_id is always injected server-side — never from LLM args
            args = {k: v for k, v in tc["args"].items() if k != "user_id"}
            result = await fn(user_id, **args)

        tool_messages.append(
            ToolMessage(
                content=json.dumps(result),
                name=tc["name"],
                tool_call_id=tc["id"],
            )
        )

    return {"messages": tool_messages}


async def _get_graph():
    global _graph, _db_conn
    if _graph is None:
        _db_conn = await aiosqlite.connect(_CHECKPOINTS_DB)
        checkpointer = AsyncSqliteSaver(_db_conn)
        await checkpointer.setup()

        builder = StateGraph(MessagesState)
        builder.add_node("guard", _guard)
        builder.add_node("call_model", _call_model)
        builder.add_node("call_tools", _call_tools)
        builder.set_entry_point("guard")
        builder.add_conditional_edges("call_model", _should_continue)
        builder.add_edge("call_tools", "call_model")

        _graph = builder.compile(checkpointer=checkpointer)

    return _graph


def _message_text(content: str | list) -> str:
    """Plain text of a message; joins text parts if content is a list of Gemini-style parts."""
    if isinstance(content, str):
        return content
    parts = []
    for part in content:
        if isinstance(part, str):
            parts.append(part)
        elif isinstance(part, dict) and part.get("type", "text") == "text":
            parts.append(part.get("text", ""))
    return "".join(parts)


async def delete_thread_checkpoints(thread_ids: list[str]) -> None:
    """Delete the saved conversation state of these threads (the checkpointer's own method)."""
    graph = await _get_graph()
    for thread_id in thread_ids:
        await graph.checkpointer.adelete_thread(thread_id)


async def close_graph() -> None:
    """Close the checkpointer connection. Scripts must call this before exiting: aiosqlite
    runs a non-daemon thread, so an open connection keeps the process alive after main() ends."""
    global _graph, _db_conn
    if _db_conn is not None:
        await _db_conn.close()
    _graph = None
    _db_conn = None


def _pending_from_snapshot(snapshot) -> list[dict] | None:
    """Transactions awaiting confirmation if the thread is paused at interrupt(), else None."""
    for task in snapshot.tasks:
        for itr in task.interrupts:
            if isinstance(itr.value, dict) and itr.value.get("pending_transactions"):
                return itr.value["pending_transactions"]
    return None


def _thread_config(thread_id: str) -> dict:
    return {"configurable": {"thread_id": thread_id}}


async def get_thread_history(thread_id: str) -> dict:
    """What the user saw in a thread: their messages and the assistant's final text replies.

    Tool messages and AI messages that only carry tool calls are not listed themselves; the
    calls of each turn come back as tool_calls on that turn's final answer. A thread with
    no saved state yields no messages. If the thread is paused waiting for the user to
    confirm a transaction, those transactions come back as pending_transactions.
    """
    graph = await _get_graph()
    snapshot = await graph.aget_state(_thread_config(thread_id))
    messages = []
    turn: list = []  # messages since the user's last message, to build the answer's tool calls
    for m in snapshot.values.get("messages", []):
        if isinstance(m, HumanMessage):
            turn = []
            messages.append({"role": "user", "content": _message_text(m.content)})
        elif isinstance(m, AIMessage) and not m.tool_calls:
            text = _message_text(m.content)
            if text:
                messages.append(
                    {"role": "assistant", "content": text, "tool_calls": extract_tool_calls(turn)}
                )
        else:
            turn.append(m)
    return {"messages": messages, "pending_transactions": _pending_from_snapshot(snapshot)}


async def _answer_at_step_limit(graph, thread_id: str, config: dict) -> list:
    """One last model call with tool calls disabled, so the agent answers from what it has.

    The final reply is saved to the thread so history and later turns stay consistent.
    Returns the full message list, or [] if the model still produced no text.
    """
    snapshot = await graph.aget_state(_thread_config(thread_id))
    messages = list(snapshot.values.get("messages", []))

    last = messages[-1] if messages else None
    if isinstance(last, AIMessage) and not last.tool_calls:
        # Already answered; the limit was hit right after the final reply
        return messages if _message_text(last.content) else []

    # A tool call the graph never got to run would be a dangling function call: close it out
    closing = []
    if isinstance(last, AIMessage) and last.tool_calls:
        closing = [
            ToolMessage(
                content=json.dumps({"error": "Not run: step limit reached."}),
                name=tc["name"],
                tool_call_id=tc["id"],
            )
            for tc in last.tool_calls
        ]

    system = (
        _system_prompt(_today_from_config(config))
        + " You have run out of steps. Do not call any more tools: answer now using only the "
        "tool results already in this conversation."
    )
    model = _model.model_copy(update={"system_prompt": system, "allow_tool_calls": False})
    final = await model.ainvoke(
        messages_for_model(messages + closing), config={"callbacks": config["callbacks"]}
    )
    if not _message_text(final.content):
        return []

    await graph.aupdate_state(
        _thread_config(thread_id), {"messages": closing + [final]}, as_node="call_model"
    )
    return messages + closing + [final]


async def _roll_back(graph, thread_id: str, before) -> None:
    """Undo a failed run so the thread is exactly as it was before it: no duplicate question, no
    tool call without a result, no half-finished turn. Done with the checkpoint history: the thread
    is forked from the checkpoint taken before the run, and that fork becomes the latest state.
    A thread that had no checkpoint before is deleted. A failure here is logged, never raised, so
    it cannot hide the error that caused it."""
    try:
        configurable = before.config.get("configurable") or {}
        if not configurable.get("checkpoint_id"):
            await graph.checkpointer.adelete_thread(thread_id)
        else:
            await graph.aupdate_state(before.config, {"messages": []}, as_node="call_model")
    except Exception:
        logger.exception("Could not roll back thread %s after a failed run", thread_id)


async def _run_graph(
    user_id: str,
    thread_id: str,
    graph_input,
    trace_name: str,
    trace_input: dict,
    timezone: str | None = None,
    roll_back_on_failure: bool = False,
) -> tuple[str, str, str, list[dict] | None, list[dict]]:
    graph = await _get_graph()

    with _langfuse.start_as_current_observation(
        name=trace_name,
        as_type="agent",
        input=trace_input,
    ) as trace:
        captured_trace_id = trace.trace_id
        langfuse_handler = LangfuseCallbackHandler(
            trace_context=TraceContext(trace_id=trace.trace_id, parent_span_id=trace.id),
        )
        config = {
            # "today" is worked out once here, from the user's zone, and read by every node
            "configurable": {
                "thread_id": thread_id,
                "user_id": user_id,
                "today": user_today(timezone).isoformat(),
            },
            "recursion_limit": 10,
            "callbacks": [langfuse_handler],
        }
        try:
            config["configurable"]["sources"] = await load_user_sources(user_id)
        except Exception:
            pass  # without the list, `source` is just an optional account name
        usage = new_usage_collector()  # None unless DEMO_MODE is on
        if usage:
            config["callbacks"].append(usage)
        # The thread as it is before this run, to go back to if the run fails (new questions only;
        # a resume has already acted on the user's confirmation)
        before = await graph.aget_state(_thread_config(thread_id)) if roll_back_on_failure else None
        try:
            try:
                result = await graph.ainvoke(graph_input, config=config)
                messages = result["messages"]
            except GraphRecursionError:
                # Out of steps: answer from the tool results already gathered (tools turned off)
                messages = await _answer_at_step_limit(graph, thread_id, config)
        except (Exception, asyncio.CancelledError):
            if before is not None:
                # shield: the undo must finish even if the request itself is being cancelled
                await asyncio.shield(_roll_back(graph, thread_id, before))
            raise
        finally:
            await record_usage(user_id, usage)

        pending = _pending_from_snapshot(await graph.aget_state(_thread_config(thread_id)))

        last = messages[-1] if messages else None
        if pending:
            response_text = _PENDING_TEXT
        else:
            response_text = last.content if isinstance(last, AIMessage) else _FALLBACK
            response_text = response_text or _FALLBACK

        # The panel shows this turn's calls with their results; while paused for confirmation
        # nothing has run yet, so the list comes with the answer after the user decides
        tool_calls = [] if pending else extract_tool_calls(last_turn(messages))

        tool_calls_made = [
            m.tool_calls[0]["name"]
            for m in messages
            if isinstance(m, AIMessage) and m.tool_calls
        ]
        trace.update(
            output={"response": response_text, "pending_confirmation": bool(pending)},
            metadata={"tool_calls": tool_calls_made, "thread_id": thread_id},
        )

    _langfuse.flush()
    return response_text, thread_id, captured_trace_id, pending, tool_calls


async def _require_pending(thread_id: str, expected: bool) -> None:
    graph = await _get_graph()
    paused = _pending_from_snapshot(await graph.aget_state(_thread_config(thread_id))) is not None
    if paused and not expected:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Confirm or cancel the pending transaction first",
        )
    if expected and not paused:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No transaction is waiting for confirmation",
        )


async def run_agent(
    user_id: str,
    message: str,
    thread_id: str,
    timezone: str | None = None,
) -> tuple[str, str, str, list[dict] | None, list[dict]]:
    """Returns (response_text, thread_id, trace_id, pending_transactions, tool_calls)."""
    await _require_pending(thread_id, expected=False)
    return await _run_graph(
        user_id,
        thread_id,
        {"messages": [HumanMessage(content=message)]},
        "run_agent",
        {"user_id": user_id, "message": message, "thread_id": thread_id},
        timezone,
        roll_back_on_failure=True,
    )


async def resume_agent(
    user_id: str,
    thread_id: str,
    approved: bool,
    timezone: str | None = None,
) -> tuple[str, str, str, list[dict] | None, list[dict]]:
    """Resume a thread paused at the add_transaction confirmation."""
    await _require_pending(thread_id, expected=True)
    return await _run_graph(
        user_id,
        thread_id,
        Command(resume={"approved": approved}),
        "resume_agent",
        {"user_id": user_id, "approved": approved, "thread_id": thread_id},
        timezone,
    )
