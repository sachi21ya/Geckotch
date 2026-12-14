"""One request to a fresh ``claude -p`` with no tools, in an empty folder; its answer as text.

The triage request asks the model to write its JSON to a file (the fresh agents of
tri.sh had tools). Here the model has none, so a note added to its system prompt (``note``,
the caller's, as v6 gave it: apps/cli/templates/triage-note.txt) says to print that JSON
instead; the request itself is given unchanged.

The CLI prints its JSON result, so what the ask cost (``total_cost_usd``) is kept with the
answer (ADR-0133); the answer is that JSON's ``result``, the text the text format printed.

A failure that passes with time (rate limit, usage limit, login expired, network,
overloaded) is a TransientAskError, told from the others here only (ADR-0078).
"""

from __future__ import annotations

import re
import subprocess
import tempfile

from pydantic import BaseModel, ConfigDict, ValidationError

from core.ports_ask import Answered, AskError, TransientAskError

ASK_TIMEOUT_S = 600.0
# What ``claude -p`` prints when it cannot answer for a while. Matched in its whole output.
TRANSIENT = re.compile(
    r"\b(429|529)\b|rate.?limit|usage limit|overloaded"
    r"|/login|not logged in|log ?in again|oauth token|token has expired|authentication_error"
    r"|invalid api key|connection error|network|timed out|econn\w+|enotfound|etimedout|eai_again",
    re.IGNORECASE,
)


class _Result(BaseModel):
    """What ``claude -p --output-format json`` prints; only what is read here."""

    model_config = ConfigDict(extra="ignore")

    result: str = ""
    is_error: bool = False
    total_cost_usd: float | None = None


class ClaudeCliAsk:
    def __init__(
        self, executable: str = "claude", model: str | None = None, note: str = ""
    ) -> None:
        self._executable = executable
        self._model = model
        self._note = note

    def ask(self, request: str) -> str:
        return self.ask_costed(request).text

    def ask_costed(self, request: str) -> Answered:
        command = [
            self._executable,
            "-p",
            "--tools",
            "",
            "--strict-mcp-config",
            "--no-session-persistence",
            "--output-format",
            "json",
        ]
        if self._note:
            command += ["--append-system-prompt", self._note]
        if self._model:
            command += ["--model", self._model]
        with tempfile.TemporaryDirectory(prefix="nightplay-ask-") as empty:
            try:
                done = subprocess.run(
                    command,
                    input=request,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    cwd=empty,
                    check=False,
                    timeout=ASK_TIMEOUT_S,
                )
            except (OSError, subprocess.TimeoutExpired) as error:
                raise AskError(str(error)) from error
        if done.returncode != 0:
            raise failure(done.returncode, stdout=done.stdout, stderr=done.stderr)
        try:
            said = _Result.model_validate_json(done.stdout)
        except ValidationError as error:
            raise AskError(f"claude -p printed no JSON result: {done.stdout[:200]!r}") from error
        if said.is_error:
            raise failure(done.returncode, stdout=said.result, stderr=done.stderr)
        return Answered(said.result, said.total_cost_usd)


def failure(returncode: int, *, stdout: str, stderr: str) -> AskError:
    """The error for a ``claude -p`` that exited with ``returncode``: transient or not."""
    detail = (stderr or stdout).strip().splitlines()
    message = f"claude -p exit {returncode}: {detail[-1] if detail else ''}"
    if TRANSIENT.search(stderr) or TRANSIENT.search(stdout):
        return TransientAskError(message)
    return AskError(message)
