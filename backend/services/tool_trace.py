"""Turns the tool calls in a run of LangChain messages into the small, user-facing list the chat
panel shows: tool name, arguments, a short result preview, and whether the call failed.

Pure functions, no I/O. The same code builds the list for a live answer and for saved history."""
import json

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

_ROWS_SHOWN = 5
_TEXT_MAX = 500
# Arguments never shown to the user: the server-side user id and anything internal
_HIDDEN_ARGS = {"user_id"}


def _cut(text: str, limit: int = _TEXT_MAX) -> str:
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


def _value(v) -> str:
    return json.dumps(v) if isinstance(v, (dict, list)) else str(v)


def _row(row: dict) -> str:
    return _cut(", ".join(f"{k}: {_value(v)}" for k, v in row.items()))


def _rows_of(result: dict) -> list[dict] | None:
    """The list of row dicts in a tool result ({"spending": [...]}, {"rows": [...]}), if any."""
    for v in result.values():
        if isinstance(v, list) and v and all(isinstance(r, dict) for r in v):
            return v
    return None


def result_preview(result) -> str:
    """Rows: the first 5 plus a note ("and 12 more rows"). Anything else: text cut at ~500 chars."""
    if isinstance(result, dict):
        rows = _rows_of(result)
        if rows is not None:
            lines = [_row(r) for r in rows[:_ROWS_SHOWN]]
            extra = len(rows) - _ROWS_SHOWN
            if extra > 0:
                lines.append(f"and {extra} more row{'s' if extra != 1 else ''}")
            return "\n".join(lines)
        if "error" in result:
            return _cut(str(result["error"]))
        if any(isinstance(v, list) and not v for v in result.values()):
            return "No rows"
        return _cut("\n".join(f"{k}: {_value(v)}" for k, v in result.items()))
    return _cut(result if isinstance(result, str) else _value(result))


def _parse(content) -> object:
    text = content if isinstance(content, str) else "".join(
        p.get("text", "") if isinstance(p, dict) else str(p) for p in content
    )
    try:
        return json.loads(text)
    except ValueError:
        return text


def extract_tool_calls(messages: list) -> list[dict]:
    """Tool calls in the order they ran, each paired with its result message.

    `messages` should be one turn (everything after the user's message). Calls with no result
    message are reported as failed."""
    results = {m.tool_call_id: m for m in messages if isinstance(m, ToolMessage)}
    calls: list[dict] = []
    for m in messages:
        if not (isinstance(m, AIMessage) and m.tool_calls):
            continue
        for tc in m.tool_calls:
            args = {k: v for k, v in tc["args"].items() if k not in _HIDDEN_ARGS and not k.startswith("_")}
            res_msg = results.get(tc["id"])
            if res_msg is None:
                preview, failed = "No result", True
            else:
                result = _parse(res_msg.content)
                preview = result_preview(result)
                failed = isinstance(result, dict) and "error" in result
            calls.append({
                "name": tc["name"],
                "arguments": args,
                "result_preview": preview,
                "failed": failed,
                "sql": args.get("sql_query") if tc["name"] == "execute_custom_sql" else None,
            })
    return calls


def last_turn(messages: list) -> list:
    """The messages after the user's latest message."""
    for i in range(len(messages) - 1, -1, -1):
        if isinstance(messages[i], HumanMessage):
            return messages[i + 1:]
    return list(messages)
