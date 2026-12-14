"""Trim the conversation the model sees on each agent call. The saved thread is never changed.

Old tool calls and tool results are the bulk of a long thread, and the model rarely needs them
once it has answered. So each call is sent:
  - the last AGENT_FULL_TURNS user turns exactly as saved (tool calls and results included, so a
    follow-up like "what about shopping?" can still use the numbers it just fetched),
  - older turns reduced to the user's question and the final answer,
  - at most AGENT_MAX_TURNS user turns in all.
A turn starts at a user message and runs up to the next one. The current turn is always one of the
full turns, so a tool call that is waiting for the user's confirmation (add_transaction) is never
dropped, and old tool calls are dropped together with their results.

AGENT_TRIM_HISTORY=false sends the whole thread, as before.
"""
import os

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage

DEFAULT_FULL_TURNS = 3
DEFAULT_MAX_TURNS = 6


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except ValueError:
        return default


def trim_enabled() -> bool:
    """AGENT_TRIM_HISTORY, on unless set to false/0/no/off. Read on every call."""
    return os.getenv("AGENT_TRIM_HISTORY", "true").strip().lower() not in ("false", "0", "no", "off")


def trim_limits() -> tuple[int, int]:
    """(full turns, max turns), read on every call. At least one full turn is always kept, and
    the maximum is never below the number of full turns."""
    full = max(1, _int_env("AGENT_FULL_TURNS", DEFAULT_FULL_TURNS))
    return full, max(full, _int_env("AGENT_MAX_TURNS", DEFAULT_MAX_TURNS))


def _has_text(message: BaseMessage) -> bool:
    content = message.content
    if isinstance(content, str):
        return bool(content.strip())
    return any(
        (isinstance(p, str) and p.strip()) or (isinstance(p, dict) and (p.get("text") or "").strip())
        for p in content
    )


def _split_turns(messages: list[BaseMessage]) -> list[list[BaseMessage]]:
    turns: list[list[BaseMessage]] = []
    for message in messages:
        if isinstance(message, HumanMessage) or not turns:
            turns.append([])
        turns[-1].append(message)
    return turns


def _question_and_answer(turn: list[BaseMessage]) -> list[BaseMessage]:
    """The user's question and the turn's final answer, or nothing if it never got an answer
    (a half-finished turn would leave two user messages in a row)."""
    answer = next(
        (m for m in reversed(turn) if isinstance(m, AIMessage) and not m.tool_calls and _has_text(m)),
        None,
    )
    if answer is None or not isinstance(turn[0], HumanMessage):
        return []
    return [turn[0], answer]


def trim_messages(
    messages: list[BaseMessage], full_turns: int | None = None, max_turns: int | None = None
) -> list[BaseMessage]:
    """The messages to send to the model. Returns a new list; the input is not changed."""
    default_full, default_max = trim_limits()
    full_turns = default_full if full_turns is None else max(1, full_turns)
    max_turns = default_max if max_turns is None else max(full_turns, max_turns)

    turns = _split_turns(list(messages))[-max_turns:]
    older, recent = turns[:-full_turns], turns[-full_turns:]
    trimmed: list[BaseMessage] = []
    for turn in older:
        trimmed.extend(_question_and_answer(turn))
    for turn in recent:
        trimmed.extend(turn)
    return trimmed


def messages_for_model(messages: list[BaseMessage]) -> list[BaseMessage]:
    """What an agent model call is sent: the trimmed thread, or all of it if trimming is off."""
    return trim_messages(messages) if trim_enabled() else list(messages)


def turns_as_text(messages: list[BaseMessage], answer_chars: int, question_chars: int) -> list[tuple[str, str | None]]:
    """The same trimmed turns as above, as plain text only: (question, final answer) per turn,
    oldest first, the newest turn last (its answer is None while it is being asked). No tool calls
    or tool results. Answers are cut to `answer_chars` and earlier questions to `question_chars`.
    Used by the scope guard, which gets the same turn window as the agent but never the tool traffic."""
    window = trim_messages(messages)
    turns = []
    for message in window:
        if isinstance(message, HumanMessage):
            turns.append([message, None])
        elif turns and isinstance(message, AIMessage) and not message.tool_calls and _has_text(message):
            turns[-1][1] = message
    result = []
    for i, (question, answer) in enumerate(turns):
        q = _plain(question)
        a = _plain(answer)[:answer_chars] if answer is not None else None
        result.append((q if i == len(turns) - 1 else q[:question_chars], a))
    return result


def _plain(message: BaseMessage) -> str:
    content = message.content
    if isinstance(content, str):
        return content.strip()
    return "".join(
        p if isinstance(p, str) else p.get("text", "") for p in content if isinstance(p, (str, dict))
    ).strip()
