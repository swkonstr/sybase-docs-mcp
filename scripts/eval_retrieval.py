"""Evaluate retrieval quality against validation/eval_cases_{product}.json."""
from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from lib.index_db import connect, search
from lib.paths import DB_PATH


@dataclass
class EvalSummary:
    total_queries: int
    no_results_queries: int
    top1_signal_hits: int
    topk_signal_hits: int
    case_passes: int
    total_cases: int

    @property
    def no_results_percent(self) -> float:
        if self.total_queries == 0:
            return 0.0
        return round((self.no_results_queries / self.total_queries) * 100, 2)

    @property
    def top1_accuracy(self) -> float:
        if self.total_queries == 0:
            return 0.0
        return round((self.top1_signal_hits / self.total_queries) * 100, 2)

    @property
    def recall_at_k(self) -> float:
        if self.total_queries == 0:
            return 0.0
        return round((self.topk_signal_hits / self.total_queries) * 100, 2)


def _scope_to_int(scope: str, default_top_k: int) -> int:
    if scope.startswith("top_"):
        try:
            return int(scope.split("_", 1)[1])
        except (TypeError, ValueError):
            return default_top_k
    return default_top_k


def _collect_signals(case: dict) -> list[str]:
    signals: list[str] = []
    for check in case.get("checks", []):
        if check.get("type") == "co_presence":
            for group in check.get("groups", []):
                signals.extend(group)
        else:
            signals.extend(check.get("keywords", []))
    return sorted(set(signals))


def _text_of_rows(rows: list[dict]) -> str:
    return "\n".join(
        f"{row.get('section_title', '')}\n{row.get('section_path', '')}\n{row.get('content', '')}"
        for row in rows
    ).lower()


def _check_contains_any(
    rows: list[dict], check: dict, default_top_k: int
) -> tuple[bool, list[str]]:
    k = _scope_to_int(check.get("scope", ""), default_top_k)
    text = _text_of_rows(rows[:k])
    hits = [kw for kw in check.get("keywords", []) if kw.lower() in text]
    return bool(hits), hits


def _check_co_presence(rows: list[dict], check: dict, default_top_k: int) -> tuple[bool, list[str]]:
    k = _scope_to_int(check.get("scope", ""), default_top_k)
    text = _text_of_rows(rows[:k])
    found: list[str] = []
    all_groups_found = True
    for group in check.get("groups", []):
        group_hits = [kw for kw in group if kw.lower() in text]
        if not group_hits:
            all_groups_found = False
        else:
            found.extend(group_hits)
    return all_groups_found, found


def _check_topic_consistency(
    rows: list[dict], check: dict, default_top_k: int
) -> tuple[bool, list[str]]:
    k = _scope_to_int(check.get("scope", ""), default_top_k)
    text = _text_of_rows(rows[:k])
    hits = [kw for kw in check.get("keywords", []) if kw.lower() in text]
    return bool(hits), hits


def _evaluate_check(rows: list[dict], check: dict, default_top_k: int) -> tuple[bool, list[str]]:
    check_type = check.get("type")
    if check_type == "contains_any":
        return _check_contains_any(rows, check, default_top_k)
    if check_type == "co_presence":
        return _check_co_presence(rows, check, default_top_k)
    if check_type == "topic_consistency":
        return _check_topic_consistency(rows, check, default_top_k)
    return False, []


def evaluate(cases_file: Path, top_k: int, product: str | None) -> dict:
    payload = json.loads(cases_file.read_text(encoding="utf-8"))
    default_top_k = top_k or payload.get("default_top_k", 5)

    conn = connect(DB_PATH)
    try:
        cases_result: list[dict] = []
        total_queries = 0
        no_results_queries = 0
        top1_signal_hits = 0
        topk_signal_hits = 0
        case_passes = 0

        for case in payload.get("cases", []):
            case_signals = _collect_signals(case)
            queries_result: list[dict] = []
            aggregate_rows: list[dict] = []

            for query in case.get("queries", []):
                rows = search(conn, query=query, product=product, limit=default_top_k)
                aggregate_rows.extend(rows)
                total_queries += 1

                text_all = _text_of_rows(rows)
                text_top1 = _text_of_rows(rows[:1])
                found_signals = [signal for signal in case_signals if signal.lower() in text_all]
                top1_signals = [signal for signal in case_signals if signal.lower() in text_top1]

                if not rows:
                    no_results_queries += 1
                if found_signals:
                    topk_signal_hits += 1
                if top1_signals:
                    top1_signal_hits += 1

                queries_result.append(
                    {
                        "query": query,
                        "result_count": len(rows),
                        "found_signals": found_signals,
                        "top_results": [
                            {
                                "chunk_id": row.get("chunk_id"),
                                "score": row.get("score"),
                                "snippet": row.get("snippet"),
                                "section_title": row.get("section_title"),
                                "block_type": row.get("block_type"),
                            }
                            for row in rows
                        ],
                    }
                )

            check_results: list[dict] = []
            for check in case.get("checks", []):
                passed, hits = _evaluate_check(aggregate_rows, check, default_top_k)
                check_results.append(
                    {
                        "type": check.get("type"),
                        "scope": check.get("scope"),
                        "passed": passed,
                        "hits": sorted(set(hits)),
                        "keywords": check.get("keywords", []),
                        "groups": check.get("groups", []),
                    }
                )
            case_pass = all(item["passed"] for item in check_results) if check_results else True
            if case_pass:
                case_passes += 1

            cases_result.append(
                {
                    "id": case.get("id"),
                    "signals": case_signals,
                    "pass": case_pass,
                    "checks": check_results,
                    "queries": queries_result,
                }
            )

        summary = EvalSummary(
            total_queries=total_queries,
            no_results_queries=no_results_queries,
            top1_signal_hits=top1_signal_hits,
            topk_signal_hits=topk_signal_hits,
            case_passes=case_passes,
            total_cases=len(payload.get("cases", [])),
        )
    finally:
        conn.close()

    return {
        "run_at": datetime.now(timezone.utc).isoformat(),
        "dataset": payload.get("dataset"),
        "document": payload.get("document", {}),
        "top_k": default_top_k,
        "product": product,
        "summary": {
            "total_queries": summary.total_queries,
            "no_results_queries": summary.no_results_queries,
            "no_results_percent": summary.no_results_percent,
            "top1_accuracy_percent": summary.top1_accuracy,
            "recall_at_k_percent": summary.recall_at_k,
            "case_passes": summary.case_passes,
            "total_cases": summary.total_cases,
        },
        "cases": cases_result,
    }


def compare_reports(
    current: dict, baseline: dict, tolerance_percent: float = 0.0
) -> tuple[bool, list[str]]:
    issues: list[str] = []
    c = current["summary"]
    b = baseline["summary"]

    threshold = 1.0 + tolerance_percent / 100.0

    if c["recall_at_k_percent"] < b["recall_at_k_percent"] / threshold:
        issues.append(
            f"recall@k decreased: {c['recall_at_k_percent']} < {b['recall_at_k_percent']}"
        )
    if c["top1_accuracy_percent"] < b["top1_accuracy_percent"] / threshold:
        issues.append(
            f"top1 accuracy decreased: {c['top1_accuracy_percent']} < {b['top1_accuracy_percent']}"
        )
    if c["no_results_percent"] > b["no_results_percent"] * threshold:
        issues.append(
            f"no-results increased: {c['no_results_percent']} > {b['no_results_percent']}"
        )
    if c["case_passes"] < b["case_passes"]:
        issues.append(f"case passes decreased: {c['case_passes']} < {b['case_passes']}")
    return (len(issues) == 0), issues


def _default_cases_file(product: str | None) -> Path:
    """Cases file convention: validation/eval_cases_{product}.json."""
    if product is None:
        raise SystemExit(
            "Specify --product (e.g. ase15.5) or --cases-file explicitly. "
            "Cases are split per product: validation/eval_cases_{product}.json"
        )
    return Path("validation") / f"eval_cases_{product}.json"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--cases-file",
        type=Path,
        default=None,
        help="Cases file. If omitted, derived from --product "
             "(validation/eval_cases_{product}.json).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Output report. If omitted, validation/eval_report_{product}.json.",
    )
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument(
        "--product",
        help="Product code (ase15.5, pb12.5). Selects cases file and search filter.",
    )
    parser.add_argument("--baseline-report", type=Path)
    parser.add_argument("--tolerance-percent", type=float, default=0.0)
    args = parser.parse_args()

    cases_file = args.cases_file or _default_cases_file(args.product)
    output = args.output or (Path("validation") / f"eval_report_{args.product}.json")

    if not DB_PATH.exists():
        print(f"Index not found: {DB_PATH}")
        raise SystemExit(1)
    if not cases_file.exists():
        print(f"Cases file not found: {cases_file}")
        raise SystemExit(1)

    report = evaluate(cases_file, top_k=args.top_k, product=args.product)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Wrote eval report -> {output}")
    print(json.dumps(report["summary"], ensure_ascii=False, indent=2))

    if args.baseline_report:
        baseline = json.loads(args.baseline_report.read_text(encoding="utf-8"))
        ok, issues = compare_reports(report, baseline, tolerance_percent=args.tolerance_percent)
        if not ok:
            print("Regression detected:")
            for issue in issues:
                print(f"  - {issue}")
            raise SystemExit(1)
        print("No regression against baseline report.")


if __name__ == "__main__":
    main()
