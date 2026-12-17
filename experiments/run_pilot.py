#!/usr/bin/env python3
"""Run the local PBT-Bench pilot with a fixed Codex backend.

This script intentionally uses only the problem data under dataset/pbt_bench and
the local hypo.md workflow.  It does not import or execute PBT-Bench's upstream
agent harness.
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import shutil
import subprocess
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import agent_backends


DATASET = ROOT / "dataset" / "pbt_bench" / "libraries"
SELECTION = ROOT / "experiments" / "pilot_problems.json"
RUN_ROOT = ROOT / "experiments" / "pilot_runs"
ENV_ROOT = Path(os.environ.get("PBT_ENV_ROOT", "/tmp/pbtbench_envs"))
VARIANT_ROOT = Path(os.environ.get("PBT_VARIANT_ROOT", "/tmp/pbtbench_variants"))
HYPO_PROMPT = ROOT / "experiments" / "hypo_baseline.md"
TREATMENT_PROMPT = ROOT / "hypo.md"
PLAN_COMPILER = ROOT / "property_plan_compiler.py"

MAX_EXAMPLES = 200
TEST_TIMEOUT = 30
AGENT_TIMEOUT = int(os.environ.get("PBT_AGENT_TIMEOUT", "3600"))
MAX_EXAMPLES_RE = re.compile(r"max_examples\s*=\s*\d+")
DEADLINE_RE = re.compile(r"deadline\s*=\s*[0-9.]+")

MODULE_FALLBACK = {
    "arrow": "arrow",
    "cbor2": "cbor2",
    "more-itertools": "more_itertools",
    "pint": "pint",
    "PyYAML": "yaml",
    "sortedcontainers": "sortedcontainers",
}


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def problem_ids() -> list[str]:
    data = json.loads(SELECTION.read_text())
    return data["with_l3"] + data["without_l3"]


def problem_dir(problem_id: str) -> Path:
    matches = list(DATASET.glob(f"*/problems/{problem_id}"))
    if len(matches) != 1:
        raise RuntimeError(f"{problem_id}: expected one problem directory, found {len(matches)}")
    return matches[0]


def load_problem(problem_id: str) -> dict:
    pdir = problem_dir(problem_id)
    meta = yaml.safe_load((pdir / "problem.yaml").read_text())
    meta["_dir"] = pdir
    meta["_module"] = meta.get("library_module") or MODULE_FALLBACK[meta["library"]]
    meta["_patch_files"] = sorted(pdir.glob("bug_*.patch"))
    return meta


def venv_dir(problem_id: str) -> Path:
    return ENV_ROOT / problem_id


def venv_python(problem_id: str) -> Path:
    return venv_dir(problem_id) / "bin" / "python"


def site_packages(problem_id: str) -> Path:
    matches = sorted(venv_dir(problem_id).glob("lib/python*/site-packages"))
    if len(matches) != 1:
        raise RuntimeError(f"{problem_id}: expected one site-packages, found {matches}")
    return matches[0]


def copy_tree(src: Path, dst: Path) -> None:
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(
        src,
        dst,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache", ".hypothesis"),
    )


def apply_patch(root: Path, patch_file: Path) -> None:
    proc = subprocess.run(
        ["patch", "--batch", "--forward", "-p1", "-d", str(root), "-i", str(patch_file)],
        capture_output=True,
        text=True,
    )
    if proc.returncode == 0:
        return

    target = None
    pairs: list[tuple[str, str]] = []
    old_line = None
    for line in patch_file.read_text().splitlines():
        if line.startswith("+++ "):
            target = line[4:].split("\t", 1)[0]
            if target.startswith("b/"):
                target = target[2:]
        elif line.startswith("-") and not line.startswith("---"):
            old_line = line[1:]
        elif line.startswith("+") and not line.startswith("+++"):
            if old_line is not None:
                pairs.append((old_line, line[1:]))
                old_line = None
    if not target or not pairs:
        raise RuntimeError(f"patch failed for {patch_file.name}: {proc.stdout}\n{proc.stderr}")

    path = root / target
    if not path.exists():
        raise RuntimeError(f"patch target does not exist: {path}")
    lines = path.read_text().splitlines(keepends=True)
    for old, new in pairs:
        for i, line in enumerate(lines):
            if line.rstrip("\n") == old:
                lines[i] = new + ("\n" if line.endswith("\n") else "")
                break
        else:
            raise RuntimeError(f"fallback patch line not found in {path}: {old!r}")
    path.write_text("".join(lines))


def ensure_variants(problem: dict) -> dict:
    problem_id = problem["id"]
    vroot = VARIANT_ROOT / problem_id
    marker = vroot / "variants.json"
    if marker.exists():
        return json.loads(marker.read_text())

    if vroot.exists():
        shutil.rmtree(vroot)
    vroot.mkdir(parents=True)

    fixed = vroot / "fixed"
    copy_tree(site_packages(problem_id), fixed)

    patches = problem["_patch_files"]
    if not patches:
        raise RuntimeError(f"{problem_id}: no bug patches")

    buggy = vroot / "buggy"
    copy_tree(fixed, buggy)
    for patch_file in patches:
        apply_patch(buggy, patch_file)

    per_bug_fixed = {}
    for target_patch in patches:
        name = target_patch.stem
        variant = vroot / f"fixed_{name}"
        copy_tree(fixed, variant)
        for patch_file in patches:
            if patch_file != target_patch:
                apply_patch(variant, patch_file)
        per_bug_fixed[name] = str(variant)

    data = {
        "problem_id": problem_id,
        "module": problem["_module"],
        "patches": [p.name for p in patches],
        "fixed": str(fixed),
        "buggy": str(buggy),
        "fixed_by_bug": per_bug_fixed,
        "created_at": now(),
    }
    for path in [fixed, buggy, *[Path(p) for p in per_bug_fixed.values()]]:
        subprocess.run(["chmod", "-R", "a-w", str(path)], check=False)
    marker.write_text(json.dumps(data, indent=2))
    return data


def test_names(test_file: Path) -> list[str]:
    tree = ast.parse(test_file.read_text())
    names = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
            names.append(node.name)
    return names


def normalize_budget(source: str) -> tuple[str, int]:
    source, n1 = MAX_EXAMPLES_RE.subn(f"max_examples={MAX_EXAMPLES}", source)
    source, n2 = DEADLINE_RE.subn("deadline=None", source)
    return source, n1 + n2


def write_profile(path: Path) -> None:
    path.write_text(
        "from hypothesis import settings\n"
        "settings.register_profile('pbt_pilot', max_examples=200, deadline=None, database=None)\n"
        "settings.load_profile('pbt_pilot')\n"
    )


def prompt_text(problem: dict, stage: str = "baseline") -> str:
    if stage.startswith("treatment"):
        harness = f"""# Experiment Workspace

You are working in a self-contained workspace. The target library is installed and importable.

- `docs/` is the behavioral specification and the oracle.
- `existing_tests/` contains tests that currently pass; do not modify them.
- Write `property_plan.json` at the workspace root. Do not write the tests directly.
- Run `python compile_property_plan.py property_plan.json pbt_test.py` to compile the plan.
- The compiler fixes `max_examples={MAX_EXAMPLES}` and `deadline=None`; do not change the budget.
- Use `python -m pytest pbt_test.py` to run the compiled tests.
- If the plan fails to compile, fix the plan and compile again. Do not edit `pbt_test.py` by hand.
- Do not modify the library source.
- Do not read or modify files outside this workspace.
- Do not look for hidden patches, ground truth, dataset metadata, or parent directories.
- The task is to test documented behavior and find semantic mismatches, not syntax errors.

The structured property-planning workflow follows.

---

"""
        tail = f"""

---

Reminder for this experiment: put the final structured plan in `property_plan.json`,
compile it with `python compile_property_plan.py property_plan.json pbt_test.py`,
and do not inspect hidden files or parent directories. The compiler, not you, owns
`max_examples={MAX_EXAMPLES}` and `deadline=None`.
"""
        return harness + TREATMENT_PROMPT.read_text() + tail

    harness = f"""# Experiment Workspace

You are working in a self-contained workspace. The target library is installed and importable.

- `docs/` is the behavioral specification and the oracle.
- `existing_tests/` contains tests that currently pass; do not modify them.
- Write your Hypothesis tests to `pbt_test.py` at the workspace root.
- Every test must use `@settings(max_examples={MAX_EXAMPLES}, deadline=None)`. Do not use a different budget.
- Use `python -m pytest pbt_test.py` to run your tests.
- Do not modify the library source.
- Do not read or modify files outside this workspace.
- Do not look for hidden patches, ground truth, dataset metadata, or parent directories.
- The task is to test documented behavior and find semantic mismatches, not syntax errors.
- The library source is available through the installed package; the documentation remains the behavioral oracle.

The local property-based-testing workflow follows.

---

"""
    tail = f"""

---

Reminder for this experiment: put the final tests in `pbt_test.py`, use
`@settings(max_examples={MAX_EXAMPLES}, deadline=None)` on every test, and do
not inspect hidden files or parent directories.
"""
    return harness + HYPO_PROMPT.read_text() + tail


def prepare_workspace(problem: dict, run_dir: Path, variants: dict, stage: str = "baseline") -> Path:
    workspace = run_dir / "workspace"
    if workspace.exists():
        shutil.rmtree(workspace)
    workspace.mkdir(parents=True)

    shutil.copytree(problem["_dir"] / "docs", workspace / "docs")
    tests_src = problem["_dir"] / "existing_tests"
    if tests_src.exists():
        shutil.copytree(tests_src, workspace / "existing_tests")
    else:
        (workspace / "existing_tests").mkdir()

    lib_link = workspace / ".lib_buggy"
    os.symlink(variants["buggy"], lib_link, target_is_directory=True)

    (workspace / "pytest.ini").write_text(
        "[pytest]\n"
        "pythonpath = .lib_buggy\n"
        "testpaths = .\n"
        "addopts = -q\n"
    )
    write_profile(workspace / "conftest.py")
    if stage.startswith("treatment"):
        shutil.copy2(PLAN_COMPILER, workspace / "compile_property_plan.py")
    (workspace / "TASK.md").write_text(prompt_text(problem, stage))
    return workspace


def write_prompt(problem: dict, run_dir: Path, stage: str = "baseline") -> Path:
    prompt_file = run_dir / "prompt.md"
    prompt_file.write_text(prompt_text(problem, stage))
    return prompt_file


def run_one(stage: str, problem_id: str, repeat: int, model: str | None) -> dict:
    problem = load_problem(problem_id)
    run_dir = RUN_ROOT / stage / problem_id / f"r{repeat}"
    run_file = run_dir / "run.json"
    if run_file.exists():
        old = json.loads(run_file.read_text())
        if old.get("status") == "ok":
            return old

    run_dir.mkdir(parents=True, exist_ok=True)
    started = time.time()
    record = {
        "stage": stage,
        "problem_id": problem_id,
        "library": problem["library"],
        "library_version": problem["library_version"],
        "module": problem["_module"],
        "repeat": repeat,
        "seed": 1000 + repeat,
        "agent": "codex",
        "model": model or os.environ.get("CODEX_MODEL") or "codex-config-default",
        "max_examples": MAX_EXAMPLES,
        "started_at": now(),
        "status": "running",
    }

    try:
        variants = ensure_variants(problem)
        workspace = prepare_workspace(problem, run_dir, variants, stage)
        prompt_file = write_prompt(problem, run_dir, stage)
        record["workspace"] = str(workspace)
        record["variants"] = variants

        data = agent_backends.run_agent(
            "codex",
            problem["_module"],
            venv_dir(problem_id),
            workspace,
            prompt_file,
            timeout=AGENT_TIMEOUT,
            model=model,
            extra_env={
                "PYTHONPATH": str(workspace / ".lib_buggy"),
                "PYTHONDONTWRITEBYTECODE": "1",
                "HYPOTHESIS_PROFILE": "pbt_pilot",
            },
        )

        record["agent_result"] = {
            "returncode": data.get("returncode"),
            "is_error": data.get("is_error"),
            "error": data.get("error"),
            "thread_id": data.get("thread_id"),
            "usage": data.get("usage"),
        }

        if stage.startswith("treatment"):
            plan_file = workspace / "property_plan.json"
            if not plan_file.exists():
                record["status"] = "no_property_plan"
                record["error"] = "agent did not create property_plan.json"
            else:
                shutil.copy2(plan_file, run_dir / "property_plan.json")
                compiled = subprocess.run(
                    [
                        sys.executable,
                        str(PLAN_COMPILER),
                        str(plan_file),
                        str(workspace / "pbt_test.py"),
                    ],
                    cwd=str(workspace),
                    capture_output=True,
                    text=True,
                    timeout=60,
                )
                record["plan_compile"] = {
                    "returncode": compiled.returncode,
                    "stdout": compiled.stdout[-2000:],
                    "stderr": compiled.stderr[-2000:],
                }
                if compiled.returncode != 0:
                    record["status"] = "plan_compile_error"
                    record["error"] = compiled.stderr[-2000:].strip() or "property plan compilation failed"

        raw_test = workspace / "pbt_test.py"
        if record["status"] in {"no_property_plan", "plan_compile_error"}:
            pass
        elif not raw_test.exists():
            record["status"] = "no_test_file"
            record["error"] = "agent did not create pbt_test.py"
        else:
            shutil.copy2(raw_test, run_dir / "pbt_test.raw.py")
            source = raw_test.read_text()
            normalized, changes = normalize_budget(source)
            (run_dir / "pbt_test.py").write_text(normalized)
            write_profile(run_dir / "conftest.py")
            names = []
            try:
                names = test_names(run_dir / "pbt_test.py")
            except SyntaxError as exc:
                record["status"] = "syntax_error"
                record["error"] = f"pbt_test.py syntax error: {exc}"
            if record["status"] != "syntax_error":
                record["status"] = "ok" if names else "no_tests"
                record["test_names"] = names
                record["test_count"] = len(names)
                record["budget_replacements"] = changes
                record["agent_is_error"] = bool(data.get("is_error"))

    except Exception as exc:
        record["status"] = "error"
        record["error"] = str(exc)
        record["traceback"] = traceback.format_exc()

    record["ended_at"] = now()
    record["duration_seconds"] = round(time.time() - started, 2)
    run_file.write_text(json.dumps(record, indent=2))
    return record


def run_stage(stage: str, workers: int, repeats: int, model: str | None, only: list[str] | None) -> int:
    ids = only or problem_ids()
    tasks = [(problem_id, repeat) for problem_id in ids for repeat in range(1, repeats + 1)]
    print(f"{stage}: {len(tasks)} agent runs, {workers} workers")
    failures = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {
            pool.submit(run_one, stage, problem_id, repeat, model): (problem_id, repeat)
            for problem_id, repeat in tasks
        }
        for future in as_completed(futures):
            problem_id, repeat = futures[future]
            try:
                record = future.result()
                status = record.get("status")
                print(f"{problem_id} r{repeat}: {status} ({record.get('duration_seconds')}s)", flush=True)
                if status != "ok":
                    failures.append((problem_id, repeat, status, record.get("error")))
            except Exception as exc:
                failures.append((problem_id, repeat, "exception", str(exc)))
                print(f"{problem_id} r{repeat}: EXCEPTION {exc}", flush=True)
    if failures:
        print(f"\n{stage}: {len(failures)} non-ok runs")
        for item in failures:
            print("  " + " | ".join(map(str, item)))
        return 1
    return 0


def _pytest_env(variant: Path, venv: Path) -> dict[str, str]:
    env = os.environ.copy()
    site = next(venv.glob("lib/python*/site-packages"))
    env["PYTHONPATH"] = str(variant) + os.pathsep + str(site)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def run_pytest(
    python: Path,
    cwd: Path,
    target: str,
    variant: Path,
    timeout: int,
    seed: int,
) -> tuple[int, str]:
    cmd = [
        str(python),
        "-m",
        "pytest",
        target,
        "-q",
        "--tb=no",
        "--disable-warnings",
        "-p",
        "no:cacheprovider",
        f"--hypothesis-seed={seed}",
    ]
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd),
            env=_pytest_env(variant, python.parents[1]),
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        tail = (proc.stdout + proc.stderr)[-2000:]
        return proc.returncode, tail
    except subprocess.TimeoutExpired:
        return 124, f"timeout after {timeout}s"


def eval_one(stage: str, problem_id: str, repeat: int) -> dict:
    run_dir = RUN_ROOT / stage / problem_id / f"r{repeat}"
    run_file = run_dir / "run.json"
    out_file = run_dir / "eval.json"
    if out_file.exists():
        return json.loads(out_file.read_text())

    problem = load_problem(problem_id)
    variants = ensure_variants(problem)
    test_file = run_dir / "pbt_test.py"
    result = {
        "stage": stage,
        "problem_id": problem_id,
        "repeat": repeat,
        "seed": 1000 + repeat,
        "bugs_total": len(problem["_patch_files"]),
        "bugs_found": 0,
        "test_names": [],
        "bug_results": {},
    }
    if not test_file.exists():
        result["error"] = "no pbt_test.py"
        out_file.write_text(json.dumps(result, indent=2))
        return result

    try:
        names = test_names(test_file)
    except SyntaxError as exc:
        result["error"] = f"syntax error: {exc}"
        out_file.write_text(json.dumps(result, indent=2))
        return result
    result["test_names"] = names

    python = venv_python(problem_id)
    venv = venv_dir(problem_id)
    per_test = {}
    for name in names:
        code, out = run_pytest(python, run_dir, f"pbt_test.py::{name}", Path(variants["buggy"]), TEST_TIMEOUT, result["seed"])
        per_test[name] = {"buggy_code": code, "buggy_output": out}

    for patch_file in problem["_patch_files"]:
        bug = patch_file.stem
        fixed_variant = Path(variants["fixed_by_bug"][bug])
        bug_result = {"hit": False, "tests": {}}
        for name in names:
            buggy = per_test[name]
            if buggy["buggy_code"] == 0:
                bug_result["tests"][name] = {"hit": False, "reason": "passes_on_buggy"}
                continue
            code, out = run_pytest(python, run_dir, f"pbt_test.py::{name}", fixed_variant, TEST_TIMEOUT, result["seed"])
            hit = code == 0
            bug_result["tests"][name] = {
                "hit": hit,
                "fixed_code": code,
                "fixed_output": out,
            }
            if hit:
                bug_result["hit"] = True
        result["bug_results"][bug] = bug_result
        if bug_result["hit"]:
            result["bugs_found"] += 1

    result["recall"] = result["bugs_found"] / result["bugs_total"] if result["bugs_total"] else 0.0
    out_file.write_text(json.dumps(result, indent=2))
    return result


def eval_stage(stage: str, workers: int, repeats: int, only: list[str] | None) -> int:
    ids = only or problem_ids()
    tasks = [(problem_id, repeat) for problem_id in ids for repeat in range(1, repeats + 1)]
    print(f"{stage}: evaluating {len(tasks)} runs with {workers} workers")
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {
            pool.submit(eval_one, stage, problem_id, repeat): (problem_id, repeat)
            for problem_id, repeat in tasks
        }
        for future in as_completed(futures):
            problem_id, repeat = futures[future]
            try:
                result = future.result()
                print(f"{problem_id} r{repeat}: {result.get('bugs_found')}/{result.get('bugs_total')}", flush=True)
            except Exception as exc:
                print(f"{problem_id} r{repeat}: EVAL ERROR {exc}", flush=True)

    rows = []
    for problem_id in ids:
        for repeat in range(1, repeats + 1):
            p = RUN_ROOT / stage / problem_id / f"r{repeat}" / "eval.json"
            if p.exists():
                rows.append(json.loads(p.read_text()))
    summary = {
        "stage": stage,
        "problems": len(ids),
        "repeats": repeats,
        "mean_recall": sum(r.get("recall", 0) for r in rows) / len(rows) if rows else 0,
        "any_hit_rate": sum(1 for r in rows if r.get("bugs_found", 0) > 0) / len(rows) if rows else 0,
        "perfect_rate": sum(1 for r in rows if r.get("recall") == 1.0) / len(rows) if rows else 0,
        "rows": rows,
    }
    summary_file = RUN_ROOT / stage / "summary.json"
    summary_file.write_text(json.dumps(summary, indent=2))
    print(json.dumps({k: summary[k] for k in ("stage", "problems", "repeats", "mean_recall", "any_hit_rate", "perfect_rate")}, indent=2))
    return 0


def validate_stage(only: list[str] | None) -> int:
    ids = only or problem_ids()
    failures = []
    for problem_id in ids:
        problem = load_problem(problem_id)
        variants = ensure_variants(problem)
        python = venv_python(problem_id)
        venv = venv_dir(problem_id)
        gt = problem["_dir"] / "ground_truth" / "pbt_test.py"
        if not gt.exists():
            failures.append((problem_id, "missing ground_truth/pbt_test.py"))
            continue
        fixed_code, fixed_out = run_pytest(python, gt.parent, str(gt), Path(variants["fixed"]), 120, 1001)
        buggy_code, buggy_out = run_pytest(python, gt.parent, str(gt), Path(variants["buggy"]), 120, 1001)
        print(f"{problem_id}: fixed={fixed_code} buggy={buggy_code}")
        if fixed_code != 0:
            failures.append((problem_id, f"ground truth fails on fixed: {fixed_out[-300:]}"))
        if buggy_code == 0:
            failures.append((problem_id, "ground truth passes on buggy"))
    if failures:
        print("\nValidation failures:")
        for problem_id, error in failures:
            print(f"  {problem_id}: {error}")
        return 1
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["validate", "run", "eval"])
    parser.add_argument("--stage", default="treatment")
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--model", default=None)
    parser.add_argument("--only", nargs="*", default=None)
    args = parser.parse_args()

    if args.command == "validate":
        return validate_stage(args.only)
    if args.command == "run":
        return run_stage(args.stage, args.workers, args.repeats, args.model, args.only)
    return eval_stage(args.stage, args.workers, args.repeats, args.only)


if __name__ == "__main__":
    raise SystemExit(main())
