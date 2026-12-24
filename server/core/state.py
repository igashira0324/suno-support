from typing import Dict

# Global task state shared across routers
tasks: Dict[str, dict] = {}

# A task with one of these statuses never changes again. Overwriting one (with "cancelled", say)
# would hide a finished result from the UI.
TERMINAL_STATUSES = frozenset({"completed", "success", "failed", "error", "cancelled"})
