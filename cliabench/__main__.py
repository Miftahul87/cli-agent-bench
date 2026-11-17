"""Command line: list tasks, show an instruction, run an agent."""
from __future__ import annotations

import argparse
import json
import random
import sys
import tempfile
from pathlib import Path

from .runner import run_all
from .tasks import BY_ID, TASKS


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="cliabench")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="list the tasks")
    sh = sub.add_parser("show", help="print the instruction a task gives for a seed")
    sh.add_argument("task", choices=sorted(BY_ID))
    sh.add_argument("--seed", default="public")
    rn = sub.add_parser("run", help="run an agent on the tasks")
    rn.add_argument("--agent", default="oracle",
                    help="oracle, near-miss, noop, or a shell command that acts in its cwd")
    rn.add_argument("--seed", default="public")
    rn.add_argument("--trials", type=int, default=1, help="repeat with seeds seed#0, seed#1, ...")
    rn.add_argument("--timeout", type=float, default=60.0)
    rn.add_argument("--task", action="append", help="limit to this task id (repeatable)")
    rn.add_argument("--report", help="write the full JSON report here")
    a = ap.parse_args(argv)

    if a.cmd == "list":
        for t in TASKS:
            print(f"{t.id:18} {t.category:12} {t.summary}")
        return 0
    if a.cmd == "show":
        with tempfile.TemporaryDirectory() as d:
            state = BY_ID[a.task].setup(Path(d), random.Random(f"{a.seed}:{a.task}"))
        print(state.instruction)
        return 0

    rep = run_all(a.agent, a.seed, a.trials, a.timeout, a.task)
    for r in rep["results"]:
        print(f"{'PASS' if r['passed'] else 'FAIL'}  {r['task']:18} {r['seconds']:6.2f}s  "
              f"{'' if r['passed'] else r['reason']}")
    print(f"\n{rep['passed']}/{rep['runs']} passed ({rep['pass_rate']:.1%})  agent={a.agent} "
          f"seed={a.seed}")
    if a.report:
        Path(a.report).write_text(json.dumps(rep, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
