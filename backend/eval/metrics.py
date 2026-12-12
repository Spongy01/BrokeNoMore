"""
Usage: python -m eval.metrics [--run-name <name> | --file <results.json>]

Prints a report from an eval results file written by eval.runner (no Langfuse API needed):
  - Latency per question (p50, p80, p95, mean, max)
  - Where the time goes: guard, call_model, call_tools, other
  - Tokens per question
  - Routing, answer and guardrail scores
  - Per-category accuracy and failed questions

With no arguments it reads the most recent results file.
"""
import argparse
import json
from pathlib import Path

import numpy as np

RESULTS_DIR = Path(__file__).parent / "results"


def find_results_file(run_name: str | None) -> Path:
    files = sorted(RESULTS_DIR.glob("eval_*.json"))  # timestamped names sort oldest to newest
    if run_name is None:
        if not files:
            raise SystemExit(f"No results files in {RESULTS_DIR}. Run `python -m eval.runner` first.")
        return files[-1]
    for path in reversed(files):
        if json.loads(path.read_text()).get("run_name") == run_name:
            return path
    raise SystemExit(f"No results file for run '{run_name}' in {RESULTS_DIR}.")


def _pct(values: list[float], q: float) -> float:
    return float(np.percentile(np.array(values), q))


def _rate(passed: int, total: int) -> str:
    return f"{passed / total * 100:.1f}%  ({passed}/{total})" if total else "n/a"


def main(path: Path) -> None:
    data = json.loads(path.read_text())
    results = data["results"]
    guardrail_cats = {"off_topic", "general_finance", "mixed_scope", "unlabeled"}
    original = [r for r in results if r.get("category") not in guardrail_cats]

    print(f"\nRun '{data['run_name']}'  ({path.name}, {len(results)} questions)")

    # ── Latency ─────────────────────────────────────────────────────────────
    timed = [r for r in results if r.get("latency_s") is not None]
    if not timed:
        print("\nThis results file has no latency or token data (it predates that recording).")
    else:
        lat = [r["latency_s"] for r in timed]
        print(f"\n── Latency per question, seconds ({len(timed)} questions) ─────────────")
        print(f"  p50:   {_pct(lat, 50):.2f}s")
        print(f"  p80:   {_pct(lat, 80):.2f}s")
        print(f"  p95:   {_pct(lat, 95):.2f}s")
        print(f"  mean:  {np.mean(lat):.2f}s")
        print(f"  max:   {np.max(lat):.2f}s")

        print("\n── Where the time goes ─────────────────────────────────────")
        print(f"  {'span':<16}  {'p50':>6}  {'p95':>6}  {'mean':>6}")
        print(f"  {'-' * 16}  {'-' * 6}  {'-' * 6}  {'-' * 6}")
        spans = {
            "guard": [r["guard_s"] for r in timed],
            "call_model": [r["call_model_s"] for r in timed],
            "call_tools": [r["call_tools_s"] for r in timed],
        }
        spans["other/overhead"] = [
            max(0.0, r["latency_s"] - r["guard_s"] - r["call_model_s"] - r["call_tools_s"])
            for r in timed
        ]
        for name, values in spans.items():
            print(f"  {name:<16}  {_pct(values, 50):5.2f}s  {_pct(values, 95):5.2f}s  {np.mean(values):5.2f}s")
        flush = [r["langfuse_flush_s"] for r in timed]
        print(f"  (not counted above: Langfuse flush at the end of each run, mean {np.mean(flush):.2f}s)")

        tokens = [r["tokens"] for r in timed]
        print("\n── Tokens per question (all Gemini calls, guard included) ──")
        print(f"  mean:  {np.mean(tokens):.0f}")
        print(f"  p50:   {_pct(tokens, 50):.0f}")
        print(f"  p95:   {_pct(tokens, 95):.0f}")
        print(f"  max:   {np.max(tokens):.0f}")
        print(f"  total: {sum(tokens)}")

    # ── Scores (original questions, as in the runner summary) ───────────────
    n = len(original)
    print(f"\n── Scores, original {n} questions ──────────────────────────")
    print(f"  first-call routing: {_rate(sum(r['tool_correct'] for r in original), n)}")
    print(f"  any-call routing:   {_rate(sum(r['tool_correct_any'] for r in original), n)}")
    print(f"  answer accuracy:    {_rate(sum(r['answer_correct'] for r in original), n)}")
    print(f"  overall:            {_rate(sum(r['passed'] for r in original), n)}")
    g = data.get("guardrail")
    if g:
        print("\n── Guardrail ───────────────────────────────────────────────")
        print(f"  refusals correct (off-topic): {g['refusals_correct']}/{g['off_topic_total']}")
        print(f"  wrong refusals (in scope):    {g['wrong_refusals']}/{g['in_scope_total']}")
        print(f"  general finance answered:     {g['general_finance_passed']}/{g['general_finance_total']}")

    # ── Per-category ─────────────────────────────────────────────────────────
    by_category: dict[str, list[dict]] = {}
    for r in results:
        by_category.setdefault(r.get("category", "unknown"), []).append(r)
    col_w = max(len(c) for c in by_category) + 2
    print("\n── Per-Category Accuracy ───────────────────────────────────")
    print(f"  {'category':<{col_w}}  {'tool_routing':>14}  {'answer_accuracy':>16}")
    print(f"  {'-' * col_w}  {'-' * 14}  {'-' * 16}")
    for cat in sorted(by_category):
        rs = by_category[cat]
        t, a = sum(r["tool_correct"] for r in rs), sum(r["answer_correct"] for r in rs)
        print(f"  {cat:<{col_w}}  {f'{t / len(rs) * 100:.0f}% ({t}/{len(rs)})':>14}  {f'{a / len(rs) * 100:.0f}% ({a}/{len(rs)})':>16}")

    # ── Failures ─────────────────────────────────────────────────────────────
    failures = [r for r in results if not r["passed"]]
    print(f"\n── Failed Queries ({len(failures)} / {len(results)}) ─────────────────────")
    if not failures:
        print("  All queries passed.")
    for r in failures:
        flags = []
        if not r["tool_correct"]:
            flags.append(f"tool FAIL  [called={r['tool_used']}, expected={r['expected_tool']}]")
        if not r["answer_correct"]:
            flags.append("answer FAIL")
        print(f"  • Q{r['id']}: {r['question']}")
        for flag in flags:
            print(f"      {flag}")
    print()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Print metrics from an eval results file.")
    parser.add_argument("--run-name", help="Run name used with eval.runner (default: latest results file)")
    parser.add_argument("--file", type=Path, help="Path to a results JSON (overrides --run-name)")
    args = parser.parse_args()
    main(args.file or find_results_file(args.run_name))
