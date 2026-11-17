"""cli-agent-bench: end-state-verified command line tasks for agents."""
from .runner import run_all, run_task
from .tasks import BY_ID, TASKS

__all__ = ["TASKS", "BY_ID", "run_task", "run_all"]
