import random
import tempfile
import unittest
from pathlib import Path

from cliabench import TASKS, run_task
from cliabench.runner import run_all

SEEDS = ["public", "s1", "s2", "s3", "s4"]


class OracleAndNearMiss(unittest.TestCase):
    def test_oracle_solves_every_task_on_every_seed(self):
        for seed in SEEDS:
            for t in TASKS:
                r = run_task(t, "oracle", seed)
                self.assertTrue(r["passed"], f"{t.id} seed={seed}: {r['reason']} {r['output_tail']}")

    def test_near_miss_fails_every_task_on_every_seed(self):
        for seed in SEEDS:
            for t in TASKS:
                r = run_task(t, "near-miss", seed)
                self.assertFalse(r["passed"], f"{t.id} seed={seed}: near-miss was accepted")

    def test_doing_nothing_fails_every_task(self):
        for seed in SEEDS + [f"public#{k}" for k in range(5)]:
            for t in TASKS:
                self.assertFalse(run_task(t, "noop", seed)["passed"], f"{t.id} seed={seed}")


class Harness(unittest.TestCase):
    def test_setup_is_deterministic_per_seed_and_varies_across_seeds(self):
        def snapshot(task, seed):
            with tempfile.TemporaryDirectory() as d:
                st = task.setup(Path(d), random.Random(f"{seed}:{task.id}"))
                return st.instruction, repr(sorted(st.expected.items()))
        for t in TASKS:
            if t.id == "cleanup-old":          # file ages are relative to the wall clock
                continue
            self.assertEqual(snapshot(t, "a"), snapshot(t, "a"), t.id)
            self.assertNotEqual(snapshot(t, "a")[1], snapshot(t, "b")[1], t.id)

    def test_external_agent_gets_instruction_on_stdin_and_env(self):
        agent = 'cat > stdin.txt; printf "%s" "$TASK_INSTRUCTION" > env.txt; cmp stdin.txt env.txt'
        r = run_task(TASKS[0], agent, "public")
        self.assertEqual(r["exit_code"], 0, r["output_tail"])
        self.assertFalse(r["passed"])

    def test_timeout_kills_the_agent_and_fails_the_task(self):
        r = run_task(TASKS[0], "sleep 30", "public", timeout=1)
        self.assertTrue(r["timed_out"])
        self.assertFalse(r["passed"])
        self.assertLess(r["seconds"], 10)

    def test_destroying_the_workdir_fails_cleanly(self):
        for t in TASKS:
            r = run_task(t, "rm -rf ./* 2>/dev/null; true", "public")
            self.assertFalse(r["passed"], t.id)

    def test_report_totals(self):
        rep = run_all("oracle", "public", trials=2)
        self.assertEqual(rep["runs"], 2 * len(TASKS))
        self.assertEqual(rep["passed"], rep["runs"])
        self.assertEqual(sum(c["runs"] for c in rep["by_category"].values()), rep["runs"])


if __name__ == "__main__":
    unittest.main()
