# cli-agent-bench

[![ci](https://github.com/Miftahul87/cli-agent-bench/actions/workflows/ci.yml/badge.svg)](https://github.com/Miftahul87/cli-agent-bench/actions/workflows/ci.yml)

Command line tasks for coding agents, graded by the **end state of the
filesystem** and not by the commands that were typed.

Each of the 12 tasks ships with three things besides its instruction:

* a **verifier** that inspects the working directory after the agent is done,
* an **oracle**: a short bash script that solves it,
* a **near-miss**: a bash script that looks right and is wrong
  (`sort -u` for an order-preserving de-dupe, `grep ERROR` where the level is a
  field, `chmod -R 755`, lexical sort of version numbers, `awk -F,` on quoted
  CSV, ...).

The test suite requires the oracle to pass and the near-miss to fail on every
seed. That is the evidence that each verifier checks the hard part of its task.

Standard library only. Needs bash and GNU coreutils (Linux, or macOS with
coreutils).

## Measured results

12 tasks x 5 seeds = 60 runs per agent. Raw reports are in `results/`.

| agent | what it does | passed |
|---|---|---|
| `oracle` | reference solution per task | 60 / 60 |
| `near-miss` | plausible wrong solution per task | 0 / 60 |
| `noop` | does nothing | 0 / 60 |

No language model has been run on this benchmark yet. The table shows that the
verifiers accept correct work and reject the specific mistakes they were
designed around. It says nothing about how hard the tasks are for a model.

## Tasks

| id | category | the part that is easy to get wrong |
|---|---|---|
| find-largest | filesystem | nested tree, file names with spaces |
| log-error-count | text | level is a field; "ERROR" also appears inside INFO messages |
| fix-perms | permissions | scripts executable, nothing else; nothing group/world writable |
| dedupe-lines | text | keep order; lines differing by case or trailing space are distinct |
| archive-exclude | archive | exclusion pattern, paths inside the archive |
| symlink-latest | filesystem | v1.10.0 is newer than v1.9.3 |
| rename-ext | filesystem | extension match is case-insensitive |
| csv-sum | data | quoted fields that contain commas |
| config-edit | config | change one key in one INI section, byte-identical elsewhere |
| cleanup-old | filesystem | delete by age at any depth, keep recent files |
| json-extract | data | filter, lower-case, de-duplicate, sort |
| checksum-manifest | integrity | nested files, relative paths, byte-order sort |

Files, names, counts and (where relevant) the instruction itself are generated
from the seed, so an answer cannot be memorised. The expected end state is
computed at setup and kept in the runner's memory; it is never written into
the working directory.

## Quick start

```bash
python -m unittest discover -s unit_tests -t .     # about 3 s
python -m cliabench list
python -m cliabench show csv-sum --seed demo       # print one instruction
python -m cliabench run --agent oracle --trials 5 --report report.json
```

## Running your own agent

`--agent` takes any shell command. It is started once per task with

* the task's working directory as its current directory,
* the instruction on **stdin** and in `$TASK_INSTRUCTION`,
* the task id in `$TASK_ID`,
* a fixed environment (`PATH`, `HOME` set to the working directory, `LANG=C.UTF-8`, `TZ=UTC`).

It should change the files and exit. Exit code and output are recorded but do
not affect the result.

```bash
python -m cliabench run --agent "python my_agent.py" --seed my-private-seed --trials 3
```

A run that exceeds `--timeout` (default 60 s) is killed together with its
child processes and fails.

## What the tests check

* the oracle passes every task on 5 seeds, the near-miss fails every task on 5 seeds
* doing nothing fails every task on 10 seeds
* setup is reproducible for a seed and different between seeds
* a hung agent is killed and scored as a failure
* an agent that deletes the whole working directory fails cleanly, without crashing the run

The do-nothing test earned its place. On one of 60 runs the `symlink-latest`
setup happened to leave the pre-existing `current` link already pointing at
the right version, so an agent that did nothing passed. The setup now always
starts from the lowest version.

## Known limitations

* **Process isolation only.** The agent runs as a normal subprocess in a temp
  directory. That keeps runs independent; it is not a security boundary. Run
  the whole harness inside a container if the agent is not trusted.
* **The verifier source is on the same machine.** An agent that goes looking
  can read `cliabench/tasks.py`. The expected values still depend on the seed,
  but for a held-out evaluation keep the seed private and the agent in a
  container without this repository mounted.
* **12 tasks, all short.** Each is a single-step or few-step job. This measures
  shell correctness on edge cases, not long-horizon planning.
* **Linux-style tools.** Oracles use GNU options such as `find -printf` and
  `sort -V`. CI runs on Ubuntu only.
* `cleanup-old` uses file ages relative to the current time, so it is the one
  task whose setup is not bit-for-bit reproducible.

## Layout

```
cliabench/tasks.py    the 12 tasks: setup, verifier, oracle, near-miss
cliabench/runner.py   sandbox directory, agent process, timeout, report
cliabench/__main__.py command line
unit_tests/           harness and task tests
results/              raw reports behind the table above
```

Tested locally on Python 3.11 and 3.13 on Linux.

## License

MIT
