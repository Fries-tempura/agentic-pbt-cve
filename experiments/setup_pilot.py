#!/usr/bin/env python3
"""Create one isolated environment per pilot problem."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / "dataset" / "pbt_bench" / "libraries"
SELECTION = ROOT / "experiments" / "pilot_problems.json"
ENV_ROOT = Path(os.environ.get("PBT_ENV_ROOT", "/tmp/pbtbench_envs"))
PYTHON = sys.executable
MAX_WORKERS = int(os.environ.get("PBT_SETUP_WORKERS", "2"))

MODULE_FALLBACK = {
    "arrow": "arrow",
    "cbor2": "cbor2",
    "more-itertools": "more_itertools",
    "pint": "pint",
    "PyYAML": "yaml",
    "sortedcontainers": "sortedcontainers",
}


def selected_problems() -> list[Path]:
    data = json.loads(SELECTION.read_text())
    ids = data["with_l3"] + data["without_l3"]
    found = []
    for problem_id in ids:
        matches = list(DATASET.glob(f"*/problems/{problem_id}/problem.yaml"))
        if len(matches) != 1:
            raise RuntimeError(f"{problem_id}: expected one problem.yaml, found {len(matches)}")
        found.append(matches[0].parent)
    return found


def module_name(meta: dict) -> str:
    return meta.get("library_module") or MODULE_FALLBACK[meta["library"]]


def run(cmd: list[str], log: Path, env: dict[str, str] | None = None) -> None:
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a") as fh:
        fh.write("$ " + " ".join(cmd) + "\n")
        fh.flush()
        proc = subprocess.run(
            cmd,
            stdout=fh,
            stderr=subprocess.STDOUT,
            text=True,
            env=env,
        )
    if proc.returncode != 0:
        raise RuntimeError(f"command failed ({proc.returncode}); see {log}")


def setup_one(problem_dir: Path) -> tuple[str, str]:
    meta = yaml.safe_load((problem_dir / "problem.yaml").read_text())
    problem_id = meta["id"]
    venv = ENV_ROOT / problem_id
    python = venv / "bin" / "python"
    log = ENV_ROOT / problem_id / "setup.log"

    env_file = venv / "pbt_env.json"
    if env_file.exists() and not os.environ.get("PBT_FORCE"):
        info = json.loads(env_file.read_text())
        return problem_id, info["venv"]

    if not python.exists():
        run([PYTHON, "-m", "venv", str(venv)], log)

    pin = f"{meta['library']}=={meta['library_version']}"
    run(
        [
            str(python),
            "-m",
            "pip",
            "install",
            "--disable-pip-version-check",
            "--no-cache-dir",
            pin,
            "hypothesis==6.167.1",
            "pytest==9.1.1",
        ],
        log,
    )

    mod = module_name(meta)
    probe = (
        "import importlib, json; "
        f"m=importlib.import_module({mod!r}); "
        "print(json.dumps({'module': m.__name__, 'file': getattr(m, '__file__', None), "
        "'version': getattr(m, '__version__', None)}))"
    )
    out = subprocess.check_output([str(python), "-c", probe], text=True).strip()
    info = json.loads(out.splitlines()[-1])
    info.update(
        {
            "problem_id": problem_id,
            "library": meta["library"],
            "library_version": meta["library_version"],
            "module": mod,
            "venv": str(venv),
        }
    )
    (venv / "pbt_env.json").write_text(json.dumps(info, indent=2))
    return problem_id, str(venv)


def main() -> int:
    ENV_ROOT.mkdir(parents=True, exist_ok=True)
    problems = selected_problems()
    print(f"Setting up {len(problems)} environments in {ENV_ROOT} with {MAX_WORKERS} workers")
    failures = []
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futures = {pool.submit(setup_one, p): p for p in problems}
        for future in as_completed(futures):
            p = futures[future]
            try:
                problem_id, venv = future.result()
                print(f"OK   {problem_id} -> {venv}")
            except Exception as exc:
                failures.append((p.name, str(exc)))
                print(f"FAIL {p.name}: {exc}")
    if failures:
        print("\nFailures:")
        for problem_id, error in failures:
            print(f"  {problem_id}: {error}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
