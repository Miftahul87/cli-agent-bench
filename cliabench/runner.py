"""Runs an agent against tasks and verifies the end state."""
from __future__ import annotations

import os
import random
import shutil
import signal
import subprocess
import tempfile
import time
from pathlib import Path

from .tasks import TASKS, Task

BUILTIN = ("oracle", "near-miss", "noop")


def _env(work: Path, extra: dict) -> dict:
    """A small, fixed environment so results do not depend on the caller's shell."""
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(work),
           "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "TZ": "UTC"}
    env.update(extra)
    return env


def _run(cmd, work: Path, env: dict, stdin: str, timeout: float):
    proc = subprocess.Popen(cmd, cwd=work, env=env, stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, start_new_session=True)
    try:
        out, _ = proc.communicate(stdin, timeout=timeout)
        return proc.returncode, False, out
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)      # kill the whole process group
        except (ProcessLookupError, PermissionError):
            proc.kill()
        out, _ = proc.communicate()
        return None, True, out


def run_task(task: Task, agent: str, seed: str, timeout: float = 60.0, keep: bool = False) -> dict:
    """Set up one task, let the agent act, verify. ``agent`` is a builtin name or a shell command.

    An external agent is started with the working directory as its cwd, the
    instruction on stdin and in $TASK_INSTRUCTION, and the task id in $TASK_ID.
    """
    root = Path(tempfile.mkdtemp(prefix="cab-"))
    work = root / "work"
    work.mkdir()
    state = task.setup(work, random.Random(f"{seed}:{task.id}"))
    env = _env(work, {"TASK_ID": task.id, "TASK_INSTRUCTION": state.instruction})
    t0 = time.perf_counter()
    code, timed_out, out = 0, False, ""
    if agent in ("oracle", "near-miss"):
        script = task.oracle if agent == "oracle" else task.near_miss
        code, timed_out, out = _run(["bash", "-c", script], work, {**env, **state.params},
                                    "", timeout)
    elif agent != "noop":
        code, timed_out, out = _run(["bash", "-c", agent], work, env, state.instruction, timeout)
    seconds = time.perf_counter() - t0
    if timed_out:
        passed, reason = False, f"agent timed out after {timeout:g}s"
    else:
        try:
            passed, reason = task.verify(work, state.expected)
        except Exception as ex:          # a mangled workdir must fail the task, not the run
            passed, reason = False, f"verifier could not read the end state: {ex!r}"
    if keep:
        print(f"[kept] {task.id}: {work}")
    else:
        shutil.rmtree(root, ignore_errors=True)
    return {"task": task.id, "category": task.category, "passed": bool(passed), "reason": reason,
            "seconds": round(seconds, 3), "exit_code": code, "timed_out": timed_out,
            "output_tail": (out or "")[-400:]}


def run_all(agent: str, seed: str, trials: int = 1, timeout: float = 60.0, only=None) -> dict:
    tasks = [t for t in TASKS if not only or t.id in only]
    results = []
    for k in range(trials):
        s = seed if trials == 1 else f"{seed}#{k}"
        for t in tasks:
            results.append(dict(run_task(t, agent, s, timeout), seed=s))
    by_cat: dict = {}
    for r in results:
        c = by_cat.setdefault(r["category"], [0, 0])
        c[0] += r["passed"]
        c[1] += 1
    solved = sum(r["passed"] for r in results)
    return {"agent": agent, "seed": seed, "trials": trials, "tasks": len(tasks),
            "runs": len(results), "passed": solved,
            "pass_rate": round(solved / len(results), 4) if results else 0.0,
            "by_category": {c: {"passed": p, "runs": n} for c, (p, n) in sorted(by_cat.items())},
            "results": results}
