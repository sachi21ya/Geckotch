"""AgentPort on ``claude -p`` for a test writer (ADR-0088): the writers of v4 and G3, run as a
stage.

The writer works in its game tree (the working folder) and in its temporary and material
folders (``--add-dir``). It gets the built-in file tools and Bash, with approval only for the
file tools and for its own Godot (the wrapper the stage wrote, which gives Godot a user://
of the writer's own). Anything else is refused without asking. ``--restricted`` ignores the
user's and the project's settings and keeps the file tools inside those folders; deny rules
for the make stage's paths, the notes, every game repository and copy, and the hidden sets are
given on top. The deny paths break their words with "~" (see agent.py). What the writer is
told on top of its system prompt (``note``) is the caller's, as v6 gave it:
apps/cli/templates/writer-note.txt.

D's writer (``nightplay diff``, ADR-0142) is the one its numbers were measured with
(writer_s1c.py): ``bash=False`` takes Bash out of its tools (it runs no Godot), refuses Glob
and Grep on the deny paths as Read is, and ``budget_usd`` stops it at that cost. ``deny``
adds folders refused to every file tool (the person's repository: h2-write.py refused the
game's own repository to its writers), and ``drop_env`` takes names out of its environment
(ANTHROPIC_API_KEY, as h2-write.py did: claude -p then bills the person's Claude login).
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from adapters.host_system.limited import run_limited
from adapters.llm_claude_cli.agent import DENY_PATHS, ROLE_TOOLS
from core.ports_loop import Finished

WRITER_DENY = (
    *DENY_PATHS,
    *(
        path.replace("~", "")
        for path in (
            "//c/dev/nightplay-no~tes/**",
            "//c/dev/atob~arai*/**",
            "//c/dev/geckotch-pl~ay/**",
            "//c/dev/geckotch-ru~ns/**",
        )
    ),
)


def writer_command(
    executable: str,
    *,
    model: str | None,
    tool: Path,
    add_dirs: Sequence[Path],
    note: str,
    bash: bool = True,
    budget_usd: float | None = None,
    deny: Sequence[Path] = (),
) -> list[str]:
    """The ``claude -p`` command line of one writer (the request goes on stdin)."""
    godot = tool.as_posix()
    forms = [godot]
    if len(godot) > 2 and godot[1:3] == ":/":  # Git Bash writes a drive's x as /c/x (seen 11/28)
        forms.append(f"/{godot[0].lower()}{godot[2:]}")
    runs = tuple(rule for form in forms for rule in (f"Bash({form})", f"Bash({form} *)"))
    allowed = ("Read", "Edit", "Write", "Glob", "Grep", *(runs if bash else ()))
    refused = ("Read", "Edit", "Write") if bash else ("Read", "Edit", "Write", "Glob", "Grep")
    paths = (*WRITER_DENY, *(deny_rule(folder) for folder in deny))
    denied = tuple(f"{t}({path})" for t in refused for path in paths)
    if not bash:
        denied = (*denied, "Bash")
    tools = ROLE_TOOLS if bash else tuple(t for t in ROLE_TOOLS if t != "Bash")
    command = [executable, "-p", "--output-format", "stream-json", "--verbose",
               "--no-session-persistence", "--strict-mcp-config", "--restricted",
               "--permission-mode", "dontAsk", "--tools", ",".join(tools),
               "--allowedTools", ",".join(allowed), "--disallowedTools", ",".join(denied),
               "--append-system-prompt", note]  # fmt: skip
    for folder in add_dirs:
        command += ["--add-dir", str(folder)]
    if model:
        command += ["--model", model]
    if budget_usd is not None:
        command += ["--max-budget-usd", f"{budget_usd:g}"]
    return command


def deny_rule(folder: Path) -> str:
    """A folder as a deny path of Claude Code's rules: drive c and folder x give ``//c/x/**``,
    a POSIX /x gives ``//x/**``."""
    path = folder.as_posix()
    if len(path) > 1 and path[1] == ":":
        path = f"/{path[0].lower()}{path[2:]}"
    return f"/{path.rstrip('/')}/**"


class ClaudeCliWriter:
    def __init__(
        self,
        tool: Path,
        add_dirs: Sequence[Path],
        executable: str = "claude",
        model: str = "opus",
        *,
        note: str,
        bash: bool = True,
        budget_usd: float | None = None,
        deny: Sequence[Path] = (),
        drop_env: Sequence[str] = (),
    ) -> None:
        self._tool, self._add_dirs = tool, tuple(add_dirs)
        self._executable, self._model, self._note = executable, model, note
        self._bash, self._budget_usd = bash, budget_usd
        self._deny, self._drop_env = tuple(deny), tuple(drop_env)

    def run(self, prompt: str, *, cwd: Path, transcript: Path, timeout_s: float) -> Finished:
        command = writer_command(self._executable, model=self._model, tool=self._tool,
                                 add_dirs=self._add_dirs, note=self._note, bash=self._bash,
                                 budget_usd=self._budget_usd, deny=self._deny)  # fmt: skip
        return run_limited(command, cwd=cwd, out=transcript, timeout_s=timeout_s, stdin=prompt,
                           drop_env=self._drop_env)  # fmt: skip
