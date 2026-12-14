"""What the test writer takes from the make agent of ``claude -p`` (ADR-0076, ADR-0088): the
role's built-in tools, and the paths no agent may read (``--disallowedTools``).

Taken from loop-harness 614ef9e's ``adapters/llm_claude_cli/agent.py``, as they were there; the
make agent itself is not part of the testers' release.

The deny paths below break their words with "~", so this file does not itself trip the
gate's transcript grep when an agent reads it.
"""

from __future__ import annotations

ROLE_TOOLS = ("Read", "Edit", "Write", "Glob", "Grep", "Bash")
# "~" breaks each word and is taken out here (see the module's last paragraph).
DENY_PATHS = tuple(
    path.replace("~", "")
    for path in (
        "//c/dev/atob~arai/**",
        "//c/dev/atob~arai-holdout/**",
        "//c/dev/nightplay-hold~out*/**",
        "//c/dev/nightplay-real~dev*/**",
        "//c/dev/nightplay-notes/r6/du~el/**",
        "//c/dev/nightplay-notes/r6/w4-pm/wh~y*",
        "**/runs/*/det~ail.tsv",
        "**/runs/*/hi~ts*.tsv",
        "//c/dev/nightplay-notes/cycle/runs/hi~ts/**",
        "//c/dev/nightplay-notes/cycle/coll~ections/**",
        "**/runs/*/lo~gs/**",
        "**/runs/*/jud~ged/**",
        "//c/dev/nightplay-notes/cycle/rcham~pion/**",
    )
)
