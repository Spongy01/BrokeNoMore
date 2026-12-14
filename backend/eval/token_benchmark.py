"""
Token benchmark: one conversation in a single thread, through the real agent path (run_agent and
resume_agent), on a throwaway database and a throwaway checkpoint file.

Usage (from backend/; needs GEMINI_API_KEY or GOOGLE_API_KEY, from the environment or --env-file):
    python -m eval.token_benchmark --label baseline                 # 7 questions, 3 runs
    python -m eval.token_benchmark --label trimmed --long           # 20 questions, 3 runs
    python -m eval.token_benchmark --compare a.json b.json c.json   # one table, first file is the reference
    python -m eval.token_benchmark --info a.json b.json             # what each setup answered for the informational questions

Every model call is recorded from the usage Gemini reports, tagged "guard" (the finance-only
check) or "agent". For agent calls, input = prompt tokens (cached tokens included), cached =
the part of it served from Gemini's cache, and output = total - prompt, so output includes
thinking tokens. The Decisions API (guard) reports one total, counted as input.

Accuracy: most questions are checked against a direct SQL query on the throwaway DB; each
add_transaction request must save exactly one row. Some questions are informational only: their
answers are recorded but never fail a run.
"""
import argparse
import asyncio
import json
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable

# --- Throwaway files and settings, before the app is imported (it reads them once) ------------
# The key and model come from the environment; if they are not there, only those three values
# are copied from the .env file (read only, never printed). Nothing else in .env is used, so it
# cannot point the benchmark at the real database.
_TMP = tempfile.mkdtemp(prefix="bnm_bench_")
_DB_FILE = Path(_TMP) / "bench.db"
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{_DB_FILE}"
os.environ["CHECKPOINTS_DB_PATH"] = str(Path(_TMP) / "bench_checkpoints.db")
os.environ["DEMO_MODE"] = "false"
os.environ["LANGFUSE_TRACING_ENABLED"] = "false"  # no traces from the benchmark
os.environ.setdefault("JWT_SECRET", secrets.token_urlsafe(48))


def _borrow_model_settings(env_file: Path) -> None:
    from dotenv import dotenv_values

    values = dotenv_values(env_file) if env_file.exists() else {}
    for name in ("GOOGLE_API_KEY", "GEMINI_API_KEY", "GEMINI_MODEL"):
        if not os.environ.get(name) and values.get(name):
            os.environ[name] = values[name]
    if not os.environ.get("GOOGLE_API_KEY") and os.environ.get("GEMINI_API_KEY"):
        os.environ["GOOGLE_API_KEY"] = os.environ["GEMINI_API_KEY"]


RESULTS_DIR = Path(__file__).parent / "results"
QUESTION_TIMEOUT_S = 180
ATTEMPTS = 3
DEMO_TOKEN_CAP = 100_000  # DEMO_MAX_TOKENS_PER_USER default

FOOD, SHOPPING, TRANSPORT, ENTERTAINMENT = "Food & Dining", "Shopping", "Transportation", "Entertainment"
GROCERS = ("Trader Joe's", "Whole Foods", "Aldi", "Stop & Shop")  # the demo seed's grocery stores


# --- Dates and SQL ------------------------------------------------------------------------------

def _month_start(d: date, back: int = 0) -> date:
    d = d.replace(day=1)
    for _ in range(back):
        d = (d - timedelta(days=1)).replace(day=1)
    return d


def _months_ago(d: date, months: int) -> date:
    y, m = divmod(d.year * 12 + d.month - 1 - months, 12)
    first = date(y, m + 1, 1)
    nxt = _month_start(first + timedelta(days=32))
    return first.replace(day=min(d.day, (nxt - timedelta(days=1)).day))


@dataclass
class Ctx:
    user_id: str
    today: date
    db: sqlite3.Connection

    def __post_init__(self):
        t = self.today
        self.this_m, self.last_m, self.prev_m = _month_start(t), _month_start(t, 1), _month_start(t, 2)
        self.tomorrow = t + timedelta(days=1)
        # "the last three months" is ambiguous, so an answer may use any of these windows
        self.windows = {
            "3 full months": (_month_start(t, 3), self.this_m),
            "rolling 3 months": (_months_ago(t, 3), self.tomorrow),
            "this + 2 months": (_month_start(t, 2), self.tomorrow),
        }
        self.top_food_merchant = self.one(
            "SELECT description FROM transactions WHERE user_id=? AND transaction_type='debit' AND category=? "
            "AND date>=? AND date<? GROUP BY description ORDER BY SUM(CAST(amount AS REAL)) DESC LIMIT 1",
            FOOD, self.last_m, self.this_m,
        )

    def one(self, sql: str, *params):
        row = self.db.execute(sql, (self.user_id, *[p.isoformat() if isinstance(p, date) else p for p in params])).fetchone()
        return row[0] if row else None

    def debit_sum(self, start: date, end: date, category: str | None = None, like: str | None = None,
                  names: tuple | None = None) -> float:
        sql = "SELECT SUM(CAST(amount AS REAL)) FROM transactions WHERE user_id=? AND transaction_type='debit' AND date>=? AND date<?"
        params: list = [start, end]
        if category:
            sql, params = sql + " AND category=?", params + [category]
        if like:
            sql, params = sql + " AND description LIKE ?", params + [like]
        if names:
            sql, params = sql + " AND description IN (%s)" % ",".join("?" * len(names)), params + list(names)
        return round(float(self.one(sql, *params) or 0), 2)

    def saved_rows(self, like: str, amount: float, on: date, source: str) -> int:
        return self.one(
            "SELECT COUNT(*) FROM transactions WHERE user_id=? AND description LIKE ? AND CAST(amount AS REAL)=? "
            "AND date=? AND source=?", like, amount, on, source,
        )


_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")


def amount_match(text: str, expected: float) -> str:
    """'exact' if the text has the amount to the cent, 'rounded' if it has the amount rounded
    to the whole dollar, else 'no'."""
    best = "no"
    for token in _NUMBER.findall(text.replace("$", "")):
        try:
            n = float(token.replace(",", "").rstrip("."))
        except ValueError:
            continue
        if abs(n - expected) <= 0.005:
            return "exact"
        if "." not in token and abs(n - expected) <= 0.5:
            best = "rounded"
    return best


# --- Checks: each takes (ctx, answer) and returns a dict with "ok" ---------------------------------

def amount_check(expected: float):
    def check(ctx: Ctx, answer: str) -> dict:
        match = amount_match(answer, expected)
        return {"expected": expected, "match": match, "ok": match != "no"}
    return check


def window_check(amount_for: Callable[[Ctx, date, date], float]):
    """Passes if the answer has the amount for any reading of 'the last three months'."""
    def check(ctx: Ctx, answer: str) -> dict:
        found = {name: amount_for(ctx, *span) for name, span in ctx.windows.items()}
        ok = [name for name, v in found.items() if amount_match(answer, v) != "no"]
        return {"expected": found, "match": ok[0] if ok else "no", "matched_window": ok, "ok": bool(ok)}
    return check


def last_month_food(ctx):  # Q1
    return ctx.debit_sum(ctx.last_m, ctx.this_m, FOOD)


def check_q1(ctx, answer):
    return amount_check(last_month_food(ctx))(ctx, answer)


def check_q2(ctx, answer):
    return amount_check(ctx.debit_sum(ctx.prev_m, ctx.last_m, FOOD))(ctx, answer)


def check_q4(ctx, answer):  # all-time total at last month's top food merchant, before anything is added
    total = round(float(ctx.one(
        "SELECT SUM(CAST(amount AS REAL)) FROM transactions WHERE user_id=? AND transaction_type='debit' AND description=?",
        ctx.top_food_merchant) or 0), 2)
    return {**amount_check(total)(ctx, answer), "merchant": ctx.top_food_merchant}


def check_q7(ctx, answer):  # this month's food spending, with the first added transaction
    return amount_check(ctx.debit_sum(ctx.this_m, ctx.tomorrow, FOOD))(ctx, answer)


def check_q10(ctx, answer):
    return amount_check(ctx.debit_sum(ctx.last_m, ctx.this_m, TRANSPORT))(ctx, answer)


def check_q12(ctx, answer):
    return window_check(lambda c, s, e: c.debit_sum(s, e, like="Starbucks%"))(ctx, answer)


def _biggest(ctx, start, end):
    return round(float(ctx.one(
        "SELECT MAX(CAST(amount AS REAL)) FROM transactions WHERE user_id=? AND transaction_type='debit' AND date>=? AND date<?",
        start, end) or 0), 2)


def check_q13(ctx, answer):
    return window_check(_biggest)(ctx, answer)


def check_q14(ctx, answer):
    """The account of the biggest purchase (every row tied for the biggest counts)."""
    sources = set()
    for start, end in ctx.windows.values():
        top = _biggest(ctx, start, end)
        for (source,) in ctx.db.execute(
            "SELECT DISTINCT source FROM transactions WHERE user_id=? AND transaction_type='debit' "
            "AND CAST(amount AS REAL)=? AND date>=? AND date<?", (ctx.user_id, top, start.isoformat(), end.isoformat())
        ):
            sources.add(source)
    return {"expected": sorted(sources), "ok": any(s.casefold() in answer.casefold() for s in sources)}


def check_q16(ctx, answer):
    """Groceries this month so far, now with the second added transaction. 'Groceries' could mean
    the grocery stores or the whole food category, so either number passes."""
    expected = {
        "grocery stores": ctx.debit_sum(ctx.this_m, ctx.tomorrow, names=GROCERS),
        "food category": ctx.debit_sum(ctx.this_m, ctx.tomorrow, FOOD),
    }
    ok = [k for k, v in expected.items() if amount_match(answer, v) != "no"]
    return {"expected": expected, "match": ok[0] if ok else "no", "ok": bool(ok)}


def check_q20(ctx, answer):
    rows = ctx.db.execute(
        "SELECT category, SUM(CAST(amount AS REAL)) s FROM transactions WHERE user_id=? AND transaction_type='debit' "
        "AND date>=? AND date<? GROUP BY category ORDER BY s DESC LIMIT 3",
        (ctx.user_id, ctx.last_m.isoformat(), ctx.this_m.isoformat()),
    ).fetchall()
    expected = {name: round(total, 2) for name, total in rows}
    ok = all(amount_match(answer, v) != "no" for v in expected.values())
    return {"expected": expected, "match": "all three" if ok else "no", "ok": ok}


def saved_check(like: str, amount: float, day: Callable[[Ctx], date], source: str):
    def check(ctx: Ctx, answer: str) -> dict:
        rows = ctx.saved_rows(like, amount, day(ctx), source)
        return {"saved_rows": rows, "ok": rows == 1}
    return check


# --- Informational questions: recorded, never counted --------------------------------------------

def info_q18(ctx, answer):
    food, total = last_month_food(ctx), ctx.debit_sum(ctx.last_m, ctx.this_m)
    share = round(food / total * 100, 1) if total else 0
    numbers = [float(t.replace(",", "")) for t in _NUMBER.findall(answer) if t.replace(",", "").replace(".", "", 1).isdigit()]
    return {"expected_food": food, "expected_total_spending": total, "expected_share_percent": share,
            "share_in_answer": any(abs(n - share) <= 0.06 for n in numbers)}


def info_q19(ctx, answer):
    top = ctx.top_food_merchant
    found = {
        name: {"top merchant": ctx.debit_sum(s, e, like=top), "Starbucks": ctx.debit_sum(s, e, like="Starbucks%")}
        for name, (s, e) in ctx.windows.items()
    }
    both = [n for n, v in found.items() if all(amount_match(answer, x) != "no" for x in v.values())]
    return {"top_merchant": top, "expected": found, "windows_with_both_amounts": both}


# --- The conversations ---------------------------------------------------------------------------

@dataclass
class Q:
    text: str
    check: Callable | None = None
    confirm: bool = False      # the agent pauses for confirmation; resume with "approved" like a tap on Confirm
    info: Callable | None = None


CONVERSATION = [
    Q("How much did I spend on food last month?", check_q1),
    Q("How does that compare to the month before?", check_q2),
    Q("Which merchants made up most of that?"),
    Q("How much have I spent at the top one in total?", check_q4),
    Q("What about shopping over those same two months?"),
    Q("Add $12 for lunch at Chipotle today on my Demo Credit Card.",
      saved_check("%Chipotle%", 12.0, lambda c: c.today, "Demo Credit Card"), confirm=True),
    Q("What's my food spending this month now?", check_q7),
    Q("Which subscriptions am I paying for every month?"),
    Q("How much do those cost me per month in total?"),
    Q("How much did I spend on transportation last month?", check_q10),
    Q("Was more of that Uber or Lyft?"),
    Q("How much did I spend at Starbucks over the last three months?", check_q12),
    Q("What was my biggest single purchase in the last three months?", check_q13),
    Q("Which card did I pay for that with?", check_q14),
    Q("Add $45 for groceries at Trader Joe's yesterday on my Demo Checking.",
      saved_check("%Trader Joe%", 45.0, lambda c: c.today - timedelta(days=1), "Demo Checking"), confirm=True),
    Q("How much have I spent on groceries this month now?", check_q16),
    Q("How did my entertainment spending last month compare to the month before?"),
    Q("Going back to the food total from the very first question, what share of last month's total spending was that?",
      info=info_q18),
    Q("How does the top food merchant you found earlier compare to Starbucks over the same three months?",
      info=info_q19),
    Q("What were my top 3 spending categories last month?", check_q20),
]
SHORT = 7


# --- Recording model calls ---------------------------------------------------------------------

def _install_cached_tokens() -> None:
    """Gemini's usage has the cached part of the prompt; the app drops it, so add it here (the
    benchmark's own patch, so the same code measures every setup, trimmed or not)."""
    from llm.gemini import GeminiProvider

    original = GeminiProvider._usage

    def usage(response) -> dict:
        data = original(response)
        meta = getattr(response, "usage_metadata", None)
        if data and meta:
            data["cached_tokens"] = getattr(meta, "cached_content_token_count", 0) or 0
        return data

    GeminiProvider._usage = staticmethod(usage)


def _make_recorder():
    from demo.limits import TokenUsageCollector

    class CallRecorder(TokenUsageCollector):
        """Plugs in where the demo token counter goes, and keeps every call instead of a total."""

        def __init__(self) -> None:
            super().__init__()
            self.calls: list[dict] = []
            self.question = 0
            self._started: dict = {}

        def on_chat_model_start(self, serialized, messages, *, run_id, **kwargs) -> None:
            self._started[run_id] = (kwargs.get("name") or "", len(messages[0]) if messages else 0)

        def on_llm_end(self, response, *, run_id=None, **kwargs) -> None:
            name, sent = self._started.pop(run_id, ("", 0))
            usage = (response.llm_output or {}).get("token_usage") or {}
            prompt, total = int(usage.get("prompt_tokens") or 0), int(usage.get("total_tokens") or 0)
            self.calls.append({
                "question": self.question,
                "kind": "guard" if name == "scope_guard" else "agent",
                "input": prompt,
                "cached": int(usage.get("cached_tokens") or 0),
                "output": max(total - prompt, 0),
                "messages_sent": sent,
            })

        def add(self, tokens: int) -> None:  # the Decisions API guard reports a single total
            self.calls.append({
                "question": self.question, "kind": "guard", "input": int(tokens or 0),
                "cached": 0, "output": 0, "messages_sent": 1,
            })

    return CallRecorder()


# --- One conversation --------------------------------------------------------------------------

async def run_conversation(run_index: int, recorder, today: date, questions: list[Q]) -> dict:
    import services.agent_service as ag
    from database import async_session_maker
    from demo.seed import seed_demo_data
    from services.scope_guard import REFUSAL_REPLY
    from services.user_service import UserService

    async with async_session_maker() as session:
        user = await UserService().register(session, f"bench-{run_index}-{secrets.token_hex(4)}@bench.local", secrets.token_urlsafe(24))
        await seed_demo_data(session, user.id, today)
    user_id, thread_id = user.id, f"bench-thread-{run_index}-{secrets.token_hex(4)}"
    recorder.calls.clear()
    db = sqlite3.connect(_DB_FILE)
    ctx = Ctx(user_id, today, db)

    answers, errors, checks, info, refused = {}, {}, {}, {}, []
    for number, q in enumerate(questions, 1):
        recorder.question = number
        for attempt in range(1, ATTEMPTS + 1):
            try:
                async with asyncio.timeout(QUESTION_TIMEOUT_S):
                    # A failed run is rolled back by the agent, so retrying is clean
                    text, _, _, pending, _ = await ag.run_agent(user_id, q.text, thread_id)
                    if q.confirm and pending:
                        text, _, _, pending, _ = await ag.resume_agent(user_id, thread_id, True)
                answers[number] = text
                break
            except Exception as exc:  # noqa: BLE001 - record and carry on with what we have
                errors[number] = f"{type(exc).__name__}: {str(exc)[:200]}"
                if attempt == ATTEMPTS or q.confirm:
                    answers.setdefault(number, "")
                    break
                await asyncio.sleep(5 * attempt)
        if answers[number].strip() == REFUSAL_REPLY:
            refused.append(number)
        # Worked out right after the question, so it reflects the database as that question saw it
        if q.check:
            checks[str(number)] = q.check(ctx, answers[number])
        if q.info:
            info[str(number)] = {**q.info(ctx, answers[number]), "answer": answers[number]}
    db.close()

    calls = list(recorder.calls)
    per_question, cumulative = {}, 0
    for n in range(1, len(questions) + 1):
        mine = [c for c in calls if c["question"] == n]
        cumulative += sum(c["input"] + c["output"] for c in mine)
        per_question[str(n)] = {
            "input": sum(c["input"] for c in mine),
            "output": sum(c["output"] for c in mine),
            "cached": sum(c["cached"] for c in mine),
            "guard_input": sum(c["input"] for c in mine if c["kind"] == "guard"),
            "model_calls": len(mine),
            "largest_call": max((c["input"] for c in mine), default=0),
            "cumulative_tokens": cumulative,  # what the demo's per-visitor token counter would read
        }
    return {
        "run": run_index,
        "total_input": sum(c["input"] for c in calls),
        "total_output": sum(c["output"] for c in calls),
        "cached": sum(c["cached"] for c in calls),
        "model_calls": len(calls),
        "guard_calls": sum(1 for c in calls if c["kind"] == "guard"),
        "agent_input": sum(c["input"] for c in calls if c["kind"] == "agent"),
        "guard_input": sum(c["input"] for c in calls if c["kind"] == "guard"),
        "largest_call": max((c["input"] for c in calls), default=0),
        "per_question": per_question,
        "checks": checks,
        "info": info,
        "wrong_refusals": refused,
        "top_merchant": ctx.top_food_merchant,
        "errors": errors,
        "calls": calls,
        "answers": answers,
    }


def _average(runs: list[dict]) -> dict:
    n = len(runs)
    avg = lambda key: round(sum(r[key] for r in runs) / n, 1)  # noqa: E731
    questions = runs[0]["per_question"]
    return {
        "runs": n,
        "total_input": avg("total_input"),
        "total_output": avg("total_output"),
        "cached": avg("cached"),
        "model_calls": avg("model_calls"),
        "largest_call": avg("largest_call"),
        "largest_call_max": max(r["largest_call"] for r in runs),
        "agent_input": avg("agent_input"),
        "guard_input": avg("guard_input"),
        "per_question_input": {q: round(sum(r["per_question"][q]["input"] for r in runs) / n, 1) for q in questions},
        "per_question_cumulative": {q: round(sum(r["per_question"][q]["cumulative_tokens"] for r in runs) / n) for q in questions},
        "checks_passed": {q: sum(1 for r in runs if r["checks"][q]["ok"]) for q in runs[0]["checks"]},
        "wrong_refusals": sum(len(r["wrong_refusals"]) for r in runs),
    }


def _git_commit() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                              cwd=Path(__file__).parent).stdout.strip()
    except Exception:  # noqa: BLE001
        return "unknown"


def print_report(data: dict) -> None:
    for r in data["runs"]:
        print(
            f"run {r['run']}: input {r['total_input']:,} (cached {r['cached']:,})  output {r['total_output']:,}  "
            f"calls {r['model_calls']} ({r['guard_calls']} guard)  largest call {r['largest_call']:,}  "
            f"guard input {r['guard_input']:,}"
        )
        bad = [f"Q{q}" for q, c in r["checks"].items() if not c["ok"]]
        print(f"   checks passed {len(r['checks']) - len(bad)}/{len(r['checks'])}" + (f"  WRONG: {' '.join(bad)}" if bad else "")
              + (f"  refused: {r['wrong_refusals']}" if r["wrong_refusals"] else "")
              + (f"  errors: {r['errors']}" if r["errors"] else ""))
    a = data["average"]
    print(
        f"average of {a['runs']}: input {a['total_input']:,} (cached {a['cached']:,})  output {a['total_output']:,}  "
        f"calls {a['model_calls']}  largest call {a['largest_call']:,}  guard input {a['guard_input']:,}"
    )


async def run_benchmark(label: str, runs: int, long: bool) -> Path:
    import services.agent_service as ag
    from database import init_db
    from services.user_today import user_today

    await init_db()
    _install_cached_tokens()
    recorder = _make_recorder()
    ag.new_usage_collector = lambda: recorder  # where the demo token counter plugs in

    async def _discard(user_id, collector):
        return None

    ag.record_usage = _discard

    questions = CONVERSATION if long else CONVERSATION[:SHORT]
    today = user_today(None)
    results = []
    try:
        for i in range(1, runs + 1):
            started = time.time()
            results.append(await run_conversation(i, recorder, today, questions))
            print(f"finished run {i} in {time.time() - started:.0f}s", flush=True)
    finally:
        await ag.close_graph()

    data = {
        "label": label,
        "length": len(questions),
        "created": datetime.now().isoformat(timespec="seconds"),
        "git_commit": _git_commit(),
        "model": os.getenv("GEMINI_MODEL", "gemini-2.5-flash"),
        "scope_guard": os.getenv("SCOPE_GUARD", "decision"),
        "agent_trim_history": os.getenv("AGENT_TRIM_HISTORY", "(not set)"),
        "agent_full_turns": os.getenv("AGENT_FULL_TURNS", "(not set)"),
        "agent_max_turns": os.getenv("AGENT_MAX_TURNS", "(not set)"),
        "today": today.isoformat(),
        "questions": [q.text for q in questions],
        "runs": results,
        "average": _average(results),
    }
    RESULTS_DIR.mkdir(exist_ok=True)
    out = RESULTS_DIR / f"token_benchmark_{label}_{datetime.now():%Y%m%d_%H%M%S}.json"
    out.write_text(json.dumps(data, indent=2))
    print_report(data)
    print(f"saved {out.relative_to(Path(__file__).parent.parent)}")
    return out


# --- Comparing saved results ---------------------------------------------------------------------

def _cap_question(cumulative: dict) -> int | None:
    return next((int(q) for q, total in cumulative.items() if total >= DEMO_TOKEN_CAP), None)


def compare(paths: list[str]) -> None:
    sets = [json.loads(Path(p).read_text()) for p in paths]
    names = [d["label"] for d in sets]
    width = max(14, *(len(n) + 2 for n in names))
    pad = lambda cells: "".join(str(c).rjust(width) for c in cells)  # noqa: E731
    first = sets[0]["average"]
    length = sets[0]["length"]

    print(f"{length} questions, average of {first['runs']} runs   (first column is the reference)")
    print(f"{'':<30}" + pad(names))
    rows = {
        "input tokens / conversation": [f"{d['average']['total_input']:,.0f}" for d in sets],
        "  vs reference": ["-"] + [f"{(d['average']['total_input'] - first['total_input']) / first['total_input'] * 100:+.1f}%" for d in sets[1:]],
        "largest single call": [f"{d['average']['largest_call']:,.0f}" for d in sets],
        "guard tokens / conversation": [f"{d['average']['guard_input']:,.0f}" for d in sets],
        "cached input tokens": [f"{d['average']['cached']:,.0f}" for d in sets],
        "output tokens": [f"{d['average']['total_output']:,.0f}" for d in sets],
        "model calls": [f"{d['average']['model_calls']:.1f}" for d in sets],
    }
    for name, cells in rows.items():
        print(f"{name:<30}" + pad(cells))
    passed = [sum(d["average"]["checks_passed"].values()) for d in sets]
    possible = [len(d["average"]["checks_passed"]) * d["average"]["runs"] for d in sets]
    print(f"{'accuracy checks passed':<30}" + pad([f"{p}/{t}" for p, t in zip(passed, possible)]))
    print(f"{'wrong refusals':<30}" + pad([d["average"]["wrong_refusals"] for d in sets]))
    print("checks that failed in any run (runs passing / runs):")
    for d in sets:
        a = d["average"]
        bad = [f"Q{q} {n}/{a['runs']}" for q, n in a["checks_passed"].items() if n < a["runs"]]
        print(f"  {d['label']}: " + (", ".join(bad) if bad else "none"))
    if length > SHORT:
        print(f"demo token cap ({DEMO_TOKEN_CAP:,}, input + output + guard), question during which it is passed:")
        for d in sets:
            cum = d["average"]["per_question_cumulative"]
            crossed = _cap_question(cum)
            per_run = [_cap_question({q: v["cumulative_tokens"] for q, v in r["per_question"].items()}) for r in d["runs"]]
            end = cum[str(length)]
            runs_text = ", ".join(f"Q{p}" if p else "not reached" for p in per_run)
            print(f"  {d['label']}: " + (f"Q{crossed} on average (runs: {runs_text}); {end:,} tokens by Q{length}"
                                         if crossed else f"not reached on average (runs: {runs_text}); {end:,} tokens by Q{length}"))


def show_info(paths: list[str]) -> None:
    for p in paths:
        d = json.loads(Path(p).read_text())
        print(f"== {d['label']}")
        for r in d["runs"]:
            for q, item in r["info"].items():
                extra = {k: v for k, v in item.items() if k != "answer"}
                print(f" run {r['run']} Q{q}: {extra}")
                print("   " + " ".join(item["answer"].split())[:420])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--label", default="run")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--long", action="store_true", help="the 20-question conversation instead of the first 7")
    parser.add_argument("--env-file", default=str(Path(__file__).parent.parent / ".env"),
                        help="read GOOGLE_API_KEY / GEMINI_MODEL from here if they are not in the environment")
    parser.add_argument("--compare", nargs="+", metavar="FILE")
    parser.add_argument("--info", nargs="+", metavar="FILE")
    args = parser.parse_args()
    try:
        if args.compare:
            compare(args.compare)
            return 0
        if args.info:
            show_info(args.info)
            return 0
        _borrow_model_settings(Path(args.env_file))
        if not os.environ.get("GOOGLE_API_KEY"):
            print("No GEMINI_API_KEY or GOOGLE_API_KEY in the environment or the env file.")
            return 1
        asyncio.run(run_benchmark(args.label, args.runs, args.long))
        return 0
    finally:
        shutil.rmtree(_TMP, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
