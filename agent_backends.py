#!/usr/bin/env python3
"""Agent CLI backends used by run.py.

The property-based-testing prompt lives in hypo.md. Claude Code consumes it as
``/hypo <target>``; Codex consumes the same text as a normal ``codex exec``
prompt. Keeping the invocation here means run.py does not need to know either
CLI's flags.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path


SUPPORTED_AGENTS = ("claude", "codex")


def _agent_env(venv_path: Path) -> dict[str, str]:
    """Environment shared by both CLIs.

    Prepending the target venv is what makes the agent's bare ``python`` and
    ``pytest`` resolve to the package under test.
    """
    venv_python = venv_path / "bin" / "python3"
    env = {
        **os.environ,
        "PYTHON": str(venv_python),
        "VIRTUAL_ENV": str(venv_path),
        "PATH": str(venv_path / "bin") + os.pathsep + os.environ.get("PATH", ""),
    }
    env.pop("PYTHONHOME", None)
    return env


def _error_data(agent: str, message: str, **extra) -> dict:
    data = {"agent": agent, "type": "error", "is_error": True, "error": message}
    data.update(extra)
    return data


def _call_claude(
    module_name: str,
    venv_path: Path,
    worker_dir: Path,
    *,
    timeout: int,
    model: str | None,
    extra_env: dict[str, str] | None = None,
) -> dict:
    cmd = [
        "claude",
        "--output-format",
        "json",
        "-p",
        f"/hypo {module_name}",
        "--allowedTools",
        "Bash(python:*)",
        "Bash(pytest:*)",
        "Edit(*.py)",
        "Edit(*.md)",
        "Edit(*.json)",
        "Write(*.py)",
        "Write(*.md)",
        "Write(*.json)",
        "Update(*.py)",
        "Update(*.md)",
        "Update(*.json)",
        "Todo",
        "WebFetch",
        "--add-dir",
        str(venv_path),
        "--permission-mode",
        "acceptEdits",
        "--model",
        model or "opus",
    ]
    env = _agent_env(venv_path)
    if extra_env:
        env.update(extra_env)
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=str(worker_dir),
            env=env,
        )
    except subprocess.TimeoutExpired:
        return _error_data("claude", "Claude call timed out", module=module_name)

    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError:
        return _error_data(
            "claude",
            "Claude failed or returned invalid JSON",
            returncode=result.returncode,
            stdout=result.stdout,
            stderr=result.stderr,
        )

    if not isinstance(data, dict):
        return _error_data(
            "claude",
            "Claude returned JSON that is not an object",
            returncode=result.returncode,
            stdout=result.stdout,
            stderr=result.stderr,
        )
    data["agent"] = "claude"
    data.setdefault("returncode", result.returncode)
    if result.returncode != 0:
        data.setdefault("is_error", True)
        data.setdefault("error", f"Claude exited with {result.returncode}")
    return data


def _parse_codex_events(stdout: str) -> tuple[str, str | None, list[str], dict]:
    """Return (last agent message, thread id, errors, usage)."""
    last_message = ""
    thread_id: str | None = None
    errors: list[str] = []
    usage: dict = {}

    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        etype = event.get("type")
        if etype == "thread.started":
            thread_id = event.get("thread_id") or thread_id
        elif etype == "turn.completed":
            usage = event.get("usage") or usage
        elif etype == "item.completed":
            item = event.get("item") or {}
            if item.get("type") == "agent_message":
                last_message = item.get("text") or last_message
            elif item.get("type") == "error":
                message = item.get("message")
                if message:
                    errors.append(str(message))
    return last_message, thread_id, errors, usage


def _call_codex(
    module_name: str,
    venv_path: Path,
    worker_dir: Path,
    prompt_file: Path,
    *,
    timeout: int,
    model: str | None,
    extra_env: dict[str, str] | None = None,
) -> dict:
    prompt = prompt_file.read_text(errors="replace").replace("$ARGUMENTS", module_name)
    prompt += f"\n\nCurrent target: {module_name}\n"

    last_message_path = worker_dir / "codex_last_message.txt"
    events_path = worker_dir / "codex_events.jsonl"
    cmd = [
        "codex",
        "-a",
        "never",
        "exec",
        "--json",
        "--color",
        "never",
        "--skip-git-repo-check",
        "-C",
        str(worker_dir),
        "--sandbox",
        "workspace-write",
        "--add-dir",
        str(venv_path),
        "-o",
        str(last_message_path),
    ]
    if model:
        cmd.extend(["-m", model])
    cmd.append("-")

    env = _agent_env(venv_path)
    if extra_env:
        env.update(extra_env)
    try:
        result = subprocess.run(
            cmd,
            input=prompt,
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=str(worker_dir),
            env=env,
        )
    except subprocess.TimeoutExpired:
        return _error_data("codex", "Codex call timed out", module=module_name)

    events_path.write_text(result.stdout, errors="replace")
    last_message, thread_id, errors, usage = _parse_codex_events(result.stdout)
    if last_message_path.exists():
        last_message = last_message_path.read_text(errors="replace").strip() or last_message

    data = {
        "agent": "codex",
        "returncode": result.returncode,
        "thread_id": thread_id,
        "result": last_message,
        "stderr": result.stderr,
        "events_file": events_path.name,
        "usage": usage,
    }
    if result.returncode != 0 or errors or not last_message:
        data.update(
            {
                "type": "error",
                "is_error": True,
                "error": "; ".join(errors)
                or (
                    f"Codex exited with {result.returncode}"
                    if result.returncode != 0
                    else "Codex returned an empty final message"
                ),
            }
        )
    else:
        data.update({"type": "result", "subtype": "success", "is_error": False})

    (worker_dir / "codex_result.json").write_text(json.dumps(data, indent=2))
    return data


def run_agent(
    agent: str,
    module_name: str,
    venv_path: Path,
    worker_dir: Path,
    prompt_file: Path,
    *,
    timeout: int = 3600,
    model: str | None = None,
    extra_env: dict[str, str] | None = None,
) -> dict:
    """Run one agent call and return a normalized result dictionary."""
    if agent == "claude":
        data = _call_claude(
            module_name,
            venv_path,
            worker_dir,
            timeout=timeout,
            model=model,
            extra_env=extra_env,
        )
        (worker_dir / "claude_result.json").write_text(json.dumps(data, indent=2))
        return data
    if agent == "codex":
        return _call_codex(
            module_name,
            venv_path,
            worker_dir,
            prompt_file,
            timeout=timeout,
            model=model,
            extra_env=extra_env,
        )
    raise ValueError(f"unsupported agent: {agent}")
