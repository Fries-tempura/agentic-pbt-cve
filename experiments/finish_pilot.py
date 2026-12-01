#!/usr/bin/env python3
"""Wait for the treatment runs, then evaluate and build the comparison report."""

from __future__ import annotations

import json
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
RUN_ROOT = ROOT / "experiments" / "pilot_runs"
EXPECTED_RUNS = 100
POLL_SECONDS = 30
MAX_WAIT_SECONDS = 6 * 60 * 60


def run_records() -> list[dict]:
    return [json.loads(path.read_text()) for path in (RUN_ROOT / "treatment").glob("*/r*/run.json")]


def main() -> int:
    started = time.time()
    last_count = -1
    last_change = time.time()
    while time.time() - started < MAX_WAIT_SECONDS:
        records = run_records()
        count = len(records)
        statuses = Counter(record.get("status") for record in records)
        if count != last_count:
            print(f"waiting: {count}/{EXPECTED_RUNS} run records, statuses={dict(statuses)}", flush=True)
            last_count = count
            last_change = time.time()
        if count >= EXPECTED_RUNS and statuses.get("ok") == EXPECTED_RUNS:
            break
        if count >= EXPECTED_RUNS and time.time() - last_change > 600:
            print(f"warning: finishing with non-ok runs: {dict(statuses)}", flush=True)
            break
        time.sleep(POLL_SECONDS)
    else:
        print("error: timed out waiting for treatment runs", flush=True)
        return 1

    print("treatment runs finished; starting F2P evaluation", flush=True)
    eval_proc = subprocess.run(
        [
            sys.executable,
            str(ROOT / "experiments" / "run_pilot.py"),
            "eval",
            "--stage",
            "treatment",
            "--repeats",
            "5",
            "--workers",
            "2",
        ],
        cwd=str(ROOT),
    )
    if eval_proc.returncode != 0:
        print(f"evaluation failed with {eval_proc.returncode}", flush=True)
        return eval_proc.returncode

    print("evaluation finished; building comparison report", flush=True)
    compare_proc = subprocess.run(
        [sys.executable, str(ROOT / "experiments" / "compare_stages.py")],
        cwd=str(ROOT),
    )
    return compare_proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())
