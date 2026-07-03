"""Evaluate validate_code against curated test cases.

Usage:
    python -m validation.eval_validate
    python -m validation.eval_validate --baseline-report validation/validate_baseline.json
    python -m validation.eval_validate --tolerance-percent 5
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))


def _load_db(product: str) -> Any:
    from lib.parser_registry import parser_type
    from lib.paths import ps_patterns_path, sql_patterns_path

    ptype = parser_type(product)
    if ptype == "sql":
        from lib.sql_validator import SqlPatternDB
        return SqlPatternDB(sql_patterns_path(product), product=product)
    if ptype == "ps":
        from lib.ps_validator import PsPatternDB
        return PsPatternDB(ps_patterns_path(product), product=product)
    return None


def evaluate(
    cases_file: Path,
    baseline_report: Path | None = None,
    tolerance_percent: float = 0,
) -> dict[str, Any]:
    data = json.loads(cases_file.read_text(encoding="utf-8"))
    total = len(data)
    if total == 0:
        return {"total_cases": 0, "error": "No cases found"}

    # Load baseline if provided
    baseline = None
    if baseline_report and baseline_report.exists():
        baseline_raw = json.loads(baseline_report.read_text(encoding="utf-8"))
        baseline = {c["id"]: c for c in baseline_raw.get("cases", [])}

    results: list[dict[str, Any]] = []
    passes = 0
    regressions = 0

    for case in data:
        cid = case["id"]
        code = case["code"]
        product = case["product"]

        db = _load_db(product)
        if db is None:
            result = {
                "id": cid,
                "pass": False,
                "error": f"No pattern DB for product '{product}'",
            }
            results.append(result)
            continue

        actual = db.validate_code(code, product=product)

        check_results: list[dict[str, Any]] = []
        case_pass = True

        # Check 1: expected_valid
        exp_valid = case.get("expected_valid", True)
        if actual["valid"] != exp_valid:
            check_results.append({
                "check": "valid",
                "pass": False,
                "expected": exp_valid,
                "actual": actual["valid"],
            })
            case_pass = False
        else:
            check_results.append({
                "check": "valid",
                "pass": True,
            })

        # Check 2: expected_warnings - verify each expected warning type appears
        exp_warnings: list[str] = case.get("expected_warnings", [])
        actual_warning_types = {w.get("type", "") for w in actual.get("warnings", [])}
        for wt in exp_warnings:
            if wt not in actual_warning_types:
                check_results.append({
                    "check": f"warning_type:{wt}",
                    "pass": False,
                    "expected": wt,
                    "actual_warnings": sorted(actual_warning_types),
                })
                case_pass = False
            else:
                check_results.append({
                    "check": f"warning_type:{wt}",
                    "pass": True,
                })

        # Check 3: expected_info_types - verify each expected info type appears
        exp_info: list[str] = case.get("expected_info_types", [])
        actual_info_types = {i.get("type", "") for i in actual.get("info", [])}
        for it in exp_info:
            if it not in actual_info_types:
                check_results.append({
                    "check": f"info_type:{it}",
                    "pass": False,
                    "expected": it,
                    "actual_info": sorted(actual_info_types),
                })
                case_pass = False
            else:
                check_results.append({
                    "check": f"info_type:{it}",
                    "pass": True,
                })

        # Regression check against baseline
        regression = False
        if baseline and cid in baseline:
            base = baseline[cid]
            if base.get("pass") and not case_pass:
                regression = True
                regressions += 1

        case_entry: dict[str, Any] = {
            "id": cid,
            "pass": case_pass,
            "regression": regression,
            "checks": check_results,
        }
        # Include actual result for baseline storage
        case_entry["actual_valid"] = actual["valid"]
        case_entry["actual_warnings"] = [
            {
                "type": w.get("type"),
                "function": w.get("function"),
                "message": w.get("message", "")[:80],
            }
            for w in actual.get("warnings", [])
        ]
        case_entry["actual_info"] = [
            {"type": i.get("type"), "message": i.get("message", "")[:80]}
            for i in actual.get("info", [])
        ]

        if case_pass:
            passes += 1
        results.append(case_entry)

    total_cases = len(results)
    pass_percent = passes / total_cases * 100 if total_cases else 0

    report: dict[str, Any] = {
        "total_cases": total_cases,
        "passes": passes,
        "pass_percent": pass_percent,
        "fails": total_cases - passes,
        "regressions": regressions,
        "cases": results,
    }

    # Tolerance check
    expected_pass_rate = 100 - tolerance_percent if tolerance_percent > 0 else 100
    report["baseline_ok"] = pass_percent >= expected_pass_rate

    return report


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Evaluate validate_code against test cases")
    parser.add_argument("--cases-file", default=REPO / "validation" / "validate_eval_cases.json",
                        type=Path, help="Path to validate_eval_cases.json")
    parser.add_argument("--output", default=REPO / "validation" / "validate_report.json",
                        type=Path, help="Path to write report JSON")
    parser.add_argument("--baseline-report", type=Path,
                        default=REPO / "validation" / "validate_baseline.json",
                        help="Baseline report for regression detection")
    parser.add_argument("--tolerance-percent", type=float, default=0,
                        help="Allowed pass rate drop from baseline (%% points)")
    args = parser.parse_args()

    report = evaluate(
        cases_file=args.cases_file,
        baseline_report=args.baseline_report,
        tolerance_percent=args.tolerance_percent,
    )

    args.output.parent.mkdir(parents=True, exist_ok=True)
    (args.output).write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Wrote validate report -> {args.output}")

    # Print summary
    print(json.dumps({
        "total_cases": report["total_cases"],
        "passes": report["passes"],
        "pass_percent": f"{report['pass_percent']:.2f}%",
        "fails": report["fails"],
        "regressions": report.get("regressions", 0),
        "baseline_ok": report.get("baseline_ok", True),
    }, indent=2))


if __name__ == "__main__":
    main()
