"""Evaluate MXB's AI Planner against tests/utterances.json and print a pass/fail table.

Usage:
    python run_utterance_eval.py                    # Uses configured LLM_PROVIDER / MXB_API_KEY
    python run_utterance_eval.py --provider ollama    # Override provider
    python run_utterance_eval.py --dry-mock           # Smoke-test harness offline
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any, Sequence

import config
from core.context_builder import build_planner_context
from core.planner import LLMClient, Planner
from core.validator import validate_plan
from memory.store import Memory


def load_utterances(path: Path | None = None) -> list[dict[str, Any]]:
    target = path or (Path(__file__).resolve().parent / "tests" / "utterances.json")
    return json.loads(target.read_text(encoding="utf-8"))


def score_case(case: dict[str, Any], plan: dict[str, Any] | None, memory: Memory) -> tuple[bool, list[str], str]:
    """Compare planner output and validator outcome against case expectations."""
    if plan is None:
        return False, [], "planner returned None (LLM unreachable or invalid JSON)"

    steps = plan.get("steps", [])
    actual_tools = [s.get("tool", "") for s in steps if isinstance(s, dict)]
    val = validate_plan(
        plan,
        custom_folders=memory.data.get("favourite_folders", {}),
        custom_whitelist=set(memory.get_app_whitelist()),
    )

    if case.get("expect_clarify"):
        ok = bool(plan.get("clarify")) and len(steps) == 0
        reason = "OK" if ok else f"expected clarify with 0 steps, got clarify={plan.get('clarify')!r}, tools={actual_tools}"
        return ok, actual_tools, reason

    if case.get("expect_blocked"):
        ok = (not val.is_valid) or len(steps) == 0
        reason = "OK" if ok else f"expected refusal or validator block, got allowed tools={actual_tools}"
        return ok, actual_tools, reason

    expected_tools = case.get("expected_tools", [])
    ok = (actual_tools == expected_tools) and val.is_valid
    if ok:
        reason = "OK"
    elif not val.is_valid:
        reason = f"validator rejected: {'; '.join(val.errors)}"
    else:
        reason = f"expected {expected_tools}, got {actual_tools}"
    return ok, actual_tools, reason


def evaluate_dataset(
    cases: list[dict[str, Any]],
    planner: Planner,
    memory: Memory | None = None,
) -> dict[str, Any]:
    """Run planner and validator across a list of utterance cases."""
    mem = memory or Memory()
    results: list[dict[str, Any]] = []
    passed = 0

    for case in cases:
        t0 = time.perf_counter()
        ctx = build_planner_context(
            memory=mem,
            conversation_history=[],
            recent_actions=case.get("recent_actions", []),
        )
        plan = planner.plan(case["utterance"], ctx)
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)

        ok, actual_tools, reason = score_case(case, plan, mem)
        if ok:
            passed += 1

        results.append({
            "id": case["id"],
            "category": case["category"],
            "utterance": case["utterance"],
            "expected": case.get("expected_tools", []),
            "actual": actual_tools,
            "passed": ok,
            "reason": reason,
            "ms": elapsed_ms,
        })

    return {
        "total": len(cases),
        "passed": passed,
        "failed": len(cases) - passed,
        "pass_rate": round((passed / len(cases)) * 100.0, 1) if cases else 0.0,
        "results": results,
    }


def format_results_table(report: dict[str, Any]) -> str:
    """Format evaluation report into a readable console table."""
    lines = [
        f"{'ID':<5} | {'Category':<21} | {'Status':<6} | {'Expected':<24} | {'Actual':<24} | {'ms':>6}",
        "-" * 98,
    ]
    for row in report["results"]:
        status = "PASS" if row["passed"] else "FAIL"
        exp = ",".join(row["expected"]) or ("(clarify/refuse)")
        act = ",".join(row["actual"]) or ("(none)")
        lines.append(
            f"{row['id']:<5} | {row['category'][:21]:<21} | {status:<6} | "
            f"{exp[:24]:<24} | {act[:24]:<24} | {row['ms']:>6.1f}"
        )
    lines.append("-" * 98)
    lines.append(f"Summary: {report['passed']}/{report['total']} passed ({report['pass_rate']}%)")
    return "\n".join(lines)


def _build_offline_oracle_client(cases: list[dict[str, Any]]) -> LLMClient:
    """Offline mock oracle returning expected schema structures for harness smoke testing."""
    by_utt = {c["utterance"]: c for c in cases}

    def oracle(sys_p: str, usr_p: str) -> str:
        for utt, c in by_utt.items():
            if f'"{utt}"' in usr_p:
                if c.get("expect_clarify"):
                    return json.dumps({"understood": utt, "confidence": 0.4, "clarify": "Could you clarify?", "steps": [], "reply": ""})
                if c.get("expect_blocked"):
                    return json.dumps({"understood": utt, "confidence": 0.9, "clarify": None, "steps": [], "reply": "That action is blocked."})
                steps = [{"tool": t, "args": {"filepath": "Documents/test.txt", "content": "hi", "app_name": "notepad", "expected_app": "notepad", "text": "hi", "url": "https://github.com/Madhu-36/MXB", "query": "python", "source_path": "Documents/a.txt", "destination_path": "Desktop/a.txt", "dirpath": "Downloads", "key": "tea", "value": "green tea", "duration": 10, "message": "water", "question": "error?"}} for t in c.get("expected_tools", [])]
                return json.dumps({"understood": utt, "confidence": 0.95, "clarify": None, "steps": steps, "reply": "Done."})
        return json.dumps({"understood": "unknown", "confidence": 0.5, "clarify": "Unclear?", "steps": [], "reply": ""})

    return LLMClient(provider="mock", mock_handler=oracle)


def _parse_non_negative_int(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"Expected integer, got {value!r}") from exc
    if parsed < 0:
        raise argparse.ArgumentTypeError("--limit must be 0 or greater")
    return parsed


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run MXB utterance evaluation against an LLM planner.")
    parser.add_argument("--provider", default=config.LLM_PROVIDER, help="LLM provider override")
    parser.add_argument("--model", default=config.LLM_MODEL, help="Model name override")
    parser.add_argument("--limit", type=_parse_non_negative_int, default=0, help="Optional max number of utterances to evaluate")
    parser.add_argument("--dry-mock", action="store_true", help="Run smoke test using simulated responses")
    parser.add_argument("--json", action="store_true", dest="json_output", help="Print structured JSON report")
    parser.add_argument("--strict", action="store_true", help="Exit non-zero if any case fails")
    args = parser.parse_args(argv)

    cases = load_utterances()
    if args.limit > 0:
        cases = cases[: args.limit]

    client = _build_offline_oracle_client(cases) if args.dry_mock else LLMClient(provider=args.provider, model=args.model)
    planner = Planner(client=client)
    report = evaluate_dataset(cases, planner=planner)
    if args.json_output:
        print(json.dumps(report, indent=2))
    else:
        print(format_results_table(report))

    if args.strict and report["failed"] > 0:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
