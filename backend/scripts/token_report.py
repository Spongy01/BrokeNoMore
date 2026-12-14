"""
Usage (from backend/):  python scripts/token_report.py [--days 3] [--traces 5]

Read-only token report for the most recent Langfuse traces. It reads
LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY and LANGFUSE_BASE_URL from the environment
(it does not load .env, and never prints or saves the keys).

It uses the v2 observations API (GET /api/public/v2/observations), because the v1
traces endpoint was removed from Langfuse Cloud. Traces are rebuilt by grouping
observations on trace_id. Token counts come from Langfuse; the per-part breakdown is
an estimate (characters / 4) of the largest model call's input as recorded in the trace.
"""
import argparse
import json
import os
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from langfuse import Langfuse

FLAG_CHARS = 2000
PREVIEW_CHARS = 150
MAX_LISTED_PARTS = 6


def tok(chars: int) -> int:
    return round(chars / 4)


def parse(raw):
    if isinstance(raw, str):
        try:
            return json.loads(raw)
        except ValueError:
            return raw
    return raw


def one_line(text: str, limit: int = PREVIEW_CHARS) -> str:
    return " ".join(str(text).split())[:limit]


def fetch_recent(client: Langfuse, days: int) -> list:
    """All observations from the last `days` days (light fields only), following the cursor."""
    now = datetime.now(timezone.utc)
    rows, cursor = [], None
    for _ in range(50):
        page = client.api.observations.get_many(
            fields="core,basic,usage",
            limit=1000,
            cursor=cursor,
            from_start_time=now - timedelta(days=days),
            to_start_time=now,
        )
        rows += page.data
        cursor = page.meta.cursor
        if not cursor:
            break
    return rows


def generations(client: Langfuse, trace_id: str) -> list:
    """The model calls of one trace, with input/output, oldest first."""
    page = client.api.observations.get_many(
        fields="core,basic,usage,io,metadata,model", type="GENERATION", trace_id=trace_id, limit=1000
    )
    return sorted(page.data, key=lambda o: o.start_time)


def usage(obs) -> tuple[int, int]:
    u = obs.usage_details or {}
    return int(u.get("input") or 0), int(u.get("output") or 0)


def model_name(obs) -> str:
    meta = parse(obs.metadata) if obs.metadata else {}
    meta = meta if isinstance(meta, dict) else {}
    return obs.provided_model_name or meta.get("ls_model_name") or "-"


def tool_call_count(obs) -> int:
    out = parse(obs.output)
    return len(out.get("tool_calls") or []) if isinstance(out, dict) else 0


def input_parts(obs) -> list[dict]:
    """Split a recorded model input into parts: {label, role, chars, text}."""
    data = parse(obs.input)
    if isinstance(data, str):
        return [{"label": "prompt", "role": "prompt", "chars": len(data), "text": data}]
    parts = []
    messages = data if isinstance(data, list) else (data or {}).get("messages", [])
    for i, m in enumerate(messages):
        if not isinstance(m, dict):
            text = str(m)
            parts.append({"label": f"#{i}", "role": "other", "chars": len(text), "text": text})
            continue
        role = {"user": "user", "human": "user", "assistant": "assistant", "ai": "assistant"}.get(
            m.get("role"), m.get("role") or "other"
        )
        content = m.get("content")
        text = content if isinstance(content, str) else json.dumps(content, default=str)
        extra = {k: v for k, v in m.items() if k not in ("role", "content", "tool_call_id")}
        extra_text = json.dumps(extra, default=str) if extra else ""
        label = {"system": "system prompt", "tool": "tool result"}.get(role, f"{role} message")
        if role == "assistant" and m.get("tool_calls"):
            label = "assistant tool call"  # includes the call arguments and thought signature
        parts.append(
            {
                "label": f"#{i} {label}",
                "role": role,
                "chars": len(text) + len(extra_text),
                "text": text or extra_text,
            }
        )
    tools = None
    if isinstance(data, dict):
        tools = data.get("tools")
    meta = parse(obs.metadata) if obs.metadata else {}
    tools = tools or (meta.get("tools") if isinstance(meta, dict) else None)
    if tools:
        text = json.dumps(tools, default=str)
        parts.append({"label": "tool definitions", "role": "tools", "chars": len(text), "text": text})
    return parts


def main() -> int:
    ap = argparse.ArgumentParser(description="Read-only token report for recent Langfuse traces.")
    ap.add_argument("--days", type=int, default=3, help="how far back to look (default 3)")
    ap.add_argument("--traces", type=int, default=5, help="how many recent traces (default 5)")
    args = ap.parse_args()

    missing = [k for k in ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_BASE_URL") if not os.environ.get(k)]
    if missing:
        print("Missing environment variables: " + ", ".join(missing))
        return 1

    # tracing_enabled=False: this script only reads, it must not send traces of its own.
    client = Langfuse(tracing_enabled=False)
    try:
        rows = fetch_recent(client, args.days)
        by_trace = defaultdict(list)
        for o in rows:
            by_trace[o.trace_id].append(o)
        recent = sorted(by_trace, key=lambda t: min(o.start_time for o in by_trace[t]), reverse=True)[: args.traces]
        if not recent:
            print(f"No traces in the last {args.days} days.")
            return 0
        report, all_calls = [], []
        for tid in recent:
            gens = generations(client, tid)
            started = min(o.start_time for o in by_trace[tid]).strftime("%m-%d %H:%MZ")
            tin = sum(usage(g)[0] for g in gens)
            tout = sum(usage(g)[1] for g in gens)
            guard = sum(1 for g in gens if g.name == "scope_guard")
            tools = sum(tool_call_count(g) for g in gens)
            report.append(
                f"trace {tid[:8]} {started}  in {tin:,}  out {tout:,}  "
                f"model calls {len(gens)}" + (f" ({guard} guard)" if guard else "") + f"  tool calls {tools}"
            )
            for n, g in enumerate(gens, 1):
                i, o = usage(g)
                kind = "guard" if g.name == "scope_guard" else "agent"
                report.append(f"  {n}. {kind:<5} in {i:>6,}  out {o:>5,}  model {model_name(g)}")
                all_calls.append((i, tid, n, g))
    except Exception as exc:  # keep the message short: never echo request headers
        print(f"Langfuse request failed: {type(exc).__name__} (status {getattr(exc, 'status_code', 'n/a')})")
        return 1

    report.append("(model name is not recorded on these observations)" if all(model_name(c[3]) == "-" for c in all_calls) else "")
    big_in, tid, n, big = max(all_calls, key=lambda c: c[0])
    parts = input_parts(big)
    est = sum(tok(p["chars"]) for p in parts)
    report += [
        "",
        f"Largest input: trace {tid[:8]} call {n}, {big_in:,} input tokens (Langfuse count)",
        f"Recorded parts total ~{est:,} tokens (chars/4); ~{max(big_in - est, 0):,} tokens are not in the trace"
        + (" (system prompt and tool definitions are not recorded)" if not any(p["role"] in ("system", "tools") for p in parts) else ""),
    ]
    by_role = defaultdict(lambda: [0, 0])
    for p in parts:
        key = p["label"].split(" ", 1)[1] if p["label"].startswith("#") else p["label"]
        by_role[key][0] += 1
        by_role[key][1] += p["chars"]
    for label, (count, chars) in by_role.items():
        report.append(f"  {label:<18} x{count:<3} {chars:>7,} chars  ~{tok(chars):>5,} tokens")
    flagged = sorted((p for p in parts if p["chars"] > FLAG_CHARS), key=lambda p: -p["chars"])
    if flagged:
        report.append(f"Parts over {FLAG_CHARS:,} chars:")
        for p in flagged[:MAX_LISTED_PARTS]:
            report.append(f"  ! {p['label']}: {p['chars']:,} chars ~{tok(p['chars']):,} tokens: {one_line(p['text'])}")
        if len(flagged) > MAX_LISTED_PARTS:
            report.append(f"  ... and {len(flagged) - MAX_LISTED_PARTS} more")
    else:
        report.append(f"No single part is over {FLAG_CHARS:,} chars.")
    print("\n".join(line for line in report if line != ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
