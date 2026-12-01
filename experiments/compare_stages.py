#!/usr/bin/env python3
"""Build a paired baseline/treatment report after both F2P evaluations finish."""

from __future__ import annotations

import json
import random
import statistics
from collections import defaultdict
from datetime import datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
RUN_ROOT = ROOT / "experiments" / "pilot_runs"
BOOTSTRAP_ROUNDS = 2000
BOOTSTRAP_SEED = 20261130


def load_summary(stage: str) -> dict:
    path = RUN_ROOT / stage / "summary.json"
    if not path.exists():
        raise SystemExit(f"missing summary: {path}")
    data = json.loads(path.read_text())
    expected = data.get("problems", 0) * data.get("repeats", 0)
    if len(data.get("rows", [])) != expected:
        raise SystemExit(
            f"incomplete summary for {stage}: {len(data.get('rows', []))}/{expected} rows"
        )
    return data


def load_runs(stage: str) -> list[dict]:
    return [json.loads(path.read_text()) for path in (RUN_ROOT / stage).glob("*/r*/run.json")]


def by_problem(rows: list[dict]) -> dict[str, list[dict]]:
    grouped: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        grouped[row["problem_id"]].append(row)
    return {problem_id: sorted(items, key=lambda item: item["repeat"]) for problem_id, items in grouped.items()}


def problem_means(rows: list[dict]) -> dict[str, float]:
    return {
        problem_id: statistics.mean(float(row.get("recall", 0.0)) for row in items)
        for problem_id, items in by_problem(rows).items()
    }


def bootstrap_mean_ci(values: list[float]) -> tuple[float, float, float]:
    rng = random.Random(BOOTSTRAP_SEED)
    means = []
    for _ in range(BOOTSTRAP_ROUNDS):
        sample = [rng.choice(values) for _ in values]
        means.append(statistics.mean(sample))
    means.sort()
    lower = means[int(0.025 * (len(means) - 1))]
    upper = means[int(0.975 * (len(means) - 1))]
    return statistics.mean(values), lower, upper


def timeout_count(stage: str) -> int:
    count = 0
    for path in (RUN_ROOT / stage).glob("*/r*/eval.json"):
        data = json.loads(path.read_text())
        for bug in data.get("bug_results", {}).values():
            for test in bug.get("tests", {}).values():
                if test.get("buggy_code") == 124 or test.get("fixed_code") == 124:
                    count += 1
    return count


def aggregate(stage: str, summary: dict) -> dict:
    runs = load_runs(stage)
    usage = [run.get("agent_result", {}).get("usage") or {} for run in runs]
    durations = [run.get("duration_seconds", 0) for run in runs]
    test_counts = [run.get("test_count", 0) for run in runs]
    return {
        "mean_recall": summary["mean_recall"],
        "any_hit_rate": summary["any_hit_rate"],
        "perfect_rate": summary["perfect_rate"],
        "timeouts": timeout_count(stage),
        "non_ok_runs": sum(1 for run in runs if run.get("status") != "ok"),
        "mean_tests": statistics.mean(test_counts) if test_counts else 0,
        "mean_duration_s": statistics.mean(durations) if durations else 0,
        "input_tokens": sum(item.get("input_tokens", 0) for item in usage),
        "cached_input_tokens": sum(item.get("cached_input_tokens", 0) for item in usage),
        "output_tokens": sum(item.get("output_tokens", 0) for item in usage),
    }


def fmt(value: float, digits: int = 3) -> str:
    return f"{value:.{digits}f}"


def main() -> int:
    baseline = load_summary("baseline")
    treatment = load_summary("treatment")
    if baseline["problems"] != treatment["problems"] or baseline["repeats"] != treatment["repeats"]:
        raise SystemExit("baseline and treatment have different problem/repeat counts")

    baseline_agg = aggregate("baseline", baseline)
    treatment_agg = aggregate("treatment", treatment)
    baseline_means = problem_means(baseline["rows"])
    treatment_means = problem_means(treatment["rows"])
    problem_ids = sorted(set(baseline_means) & set(treatment_means))
    differences = [treatment_means[problem_id] - baseline_means[problem_id] for problem_id in problem_ids]
    mean_delta, ci_low, ci_high = bootstrap_mean_ci(differences)

    metrics = [
        ("平均召回率", "mean_recall", "rate"),
        ("至少命中一个 bug", "any_hit_rate", "rate"),
        ("全部 bug 命中", "perfect_rate", "rate"),
        ("超时测试数", "timeouts", "int"),
        ("非 ok 运行数", "non_ok_runs", "int"),
        ("平均测试数", "mean_tests", "float"),
        ("平均耗时（秒）", "mean_duration_s", "float"),
    ]
    lines = [
        "# 实验对比报告",
        "",
        f"生成时间：{datetime.now().isoformat(timespec='seconds')}",
        "",
        "## 实验配置",
        "",
        f"- 题目数：{baseline['problems']}",
        f"- 每组重复次数：{baseline['repeats']}",
        f"- 每次模型运行：`max_examples=200`，`deadline=None`",
        "- 评测 seed：每个重复 `1000 + repeat`，即 `1001–1005`",
        "- 并发：2 个 agent worker",
        "- 命中定义：buggy 版本失败，并且对应单 bug 修复版本通过",
        "",
        "## 汇总",
        "",
        "| 指标 | 对照组 | 实验组 | 差值（实验 - 对照） |",
        "|---|---:|---:|---:|",
    ]
    for label, key, kind in metrics:
        baseline_value = baseline_agg[key]
        treatment_value = treatment_agg[key]
        delta = treatment_value - baseline_value
        if kind == "int":
            lines.append(f"| {label} | {baseline_value} | {treatment_value} | {delta:+d} |")
        else:
            lines.append(f"| {label} | {fmt(baseline_value)} | {fmt(treatment_value)} | {delta:+.3f} |")

    lines.extend(
        [
            f"| 输入 token 总数 | {baseline_agg['input_tokens']:,} | {treatment_agg['input_tokens']:,} | {treatment_agg['input_tokens'] - baseline_agg['input_tokens']:+,} |",
            f"| 缓存输入 token 总数 | {baseline_agg['cached_input_tokens']:,} | {treatment_agg['cached_input_tokens']:,} | {treatment_agg['cached_input_tokens'] - baseline_agg['cached_input_tokens']:+,} |",
            f"| 输出 token 总数 | {baseline_agg['output_tokens']:,} | {treatment_agg['output_tokens']:,} | {treatment_agg['output_tokens'] - baseline_agg['output_tokens']:+,} |",
            "",
            "## 配对 bootstrap",
            "",
            f"- 按题目计算 5 轮平均召回率，再做配对差值。",
            f"- 平均差值：`{mean_delta:+.3f}`",
            f"- 95% CI：`[{ci_low:+.3f}, {ci_high:+.3f}]`",
            f"- bootstrap 次数：`{BOOTSTRAP_ROUNDS}`，seed：`{BOOTSTRAP_SEED}`",
            "",
            "## 分题结果",
            "",
            "| 题目 | 对照组 | 实验组 | 差值 |",
            "|---|---:|---:|---:|",
        ]
    )
    for problem_id in problem_ids:
        lines.append(
            f"| {problem_id} | {fmt(baseline_means[problem_id])} | {fmt(treatment_means[problem_id])} | {treatment_means[problem_id] - baseline_means[problem_id]:+.3f} |"
        )
    lines.append("")

    report_path = RUN_ROOT / "comparison.md"
    report_path.write_text("\n".join(lines))
    data = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "baseline": baseline_agg,
        "treatment": treatment_agg,
        "paired_mean_recall_delta": mean_delta,
        "paired_mean_recall_delta_ci95": [ci_low, ci_high],
        "by_problem": {
            problem_id: {
                "baseline": baseline_means[problem_id],
                "treatment": treatment_means[problem_id],
                "delta": treatment_means[problem_id] - baseline_means[problem_id],
            }
            for problem_id in problem_ids
        },
    }
    (RUN_ROOT / "comparison.json").write_text(json.dumps(data, indent=2))
    print(report_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
