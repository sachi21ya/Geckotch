"""What the test writer takes from the make agent of ``claude -p`` (ADR-0076, ADR-0088): the
role's built-in tools, and the paths no agent may read (``--disallowedTools``).

Taken from loop-harness 614ef9e's ``adapters/llm_claude_cli/agent.py``, as they were there; the
make agent itself is not part of the testers' release.

The deny paths are the developers' own (deny_local.py, left out of the testers' release).
"""

from __future__ import annotations

from adapters.llm_claude_cli import deny

ROLE_TOOLS = ("Read", "Edit", "Write", "Glob", "Grep", "Bash")
# the developers' own (deny_local.py), "~" taken out of each word
DENY_PATHS = tuple(path.replace("~", "") for path in deny.AGENT_PATHS)
