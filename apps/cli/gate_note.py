"""Why the gate did not pass a writer's tests, for the second writer (ADR-0161 addendum 25).

``--retry-on-gate-fail`` (ADR-0150) gave the second writer the first's request and nothing more.
On Unity it is now told what the gate saw when it ran the first writer's tests on the version
before: its failed checks, each test that did not pass with the first lines of its failure (the
exception's type and message, then the stack), or, when the run was stopped at its limit, how
many values it had shown, the last of them, and the tests that had ended."""

from __future__ import annotations

import json
import xml.etree.ElementTree as ElementTree
from pathlib import Path

from apps.cli import write_gate
from apps.cli.write_gate import GATE
from core.i18n import Msg, t
from core.loop.codes import END, TIMED_OUT
from core.observe.compare import OBSERVE

RUN_LOG = "gate-run.log"
TESTS_TOLD = 5  # failed tests told
MESSAGE_LINES = 3  # of a failure's message
STACK_LINES = 3  # of its stack


def retry_note(writer: Path) -> str:
    """The note for the writer after ``writer``; "" when its gate left no record."""
    try:
        gate = json.loads((writer / GATE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    checks = [c for c in gate.get("checks", []) if isinstance(c, dict) and not c.get("passed")]
    said = "; ".join(f"{c.get('name')}: {c.get('detail')}" for c in checks) or "-"
    runs = _timed_out(writer / RUN_LOG) or _failed(writer)
    return "\n\n" + t(Msg.DIFF_RETRY_NOTE, checks=said, runs="\n".join(runs)) + "\n"


def _timed_out(log: Path) -> list[str]:
    text = log.read_text("utf-8", "replace") if log.is_file() else ""
    lines = text.splitlines()
    if not lines or lines[-1].strip() != f"{END} {TIMED_OUT}":
        return []
    keys = [line.split("\t", 2)[1] for line in lines if line.startswith(OBSERVE)
            and line.count("\t") >= 2]  # fmt: skip
    ended = [line[5:].split(":", 1)[0].strip() for line in lines
             if line.startswith(("PASS ", "FAIL "))]  # fmt: skip
    nothing, limit = t(Msg.DIFF_RETRY_NOTE_NOTHING), f"{write_gate.BASE_LIMIT_S:g}"
    return [t(Msg.DIFF_RETRY_NOTE_TIMED_OUT, seconds=limit, count=len(keys),
              last=keys[-1] if keys else nothing, tests=", ".join(ended) or nothing)]  # fmt: skip


def _failed(writer: Path) -> list[str]:
    """Each failed test of the gate's last results file, with its failure's first lines."""
    found = sorted(writer.glob("gate-run*.results.xml"), key=lambda p: p.stat().st_mtime)
    if not found:
        return []
    try:
        root = ElementTree.fromstring(found[-1].read_text("utf-8-sig", "replace"))
    except ElementTree.ParseError:
        return []
    told = []
    for case in root.iter("test-case"):
        if case.get("result") not in ("Failed", "Inconclusive"):
            continue
        message = (case.findtext("failure/message") or case.get("label") or "").strip()
        stack = (case.findtext("failure/stack-trace") or "").strip()
        lines = [*message.splitlines()[:MESSAGE_LINES], *stack.splitlines()[:STACK_LINES]]
        name = case.get("fullname") or case.get("name") or "?"
        told.append(t(Msg.DIFF_RETRY_NOTE_FAILED, test=name, lines="\n".join(lines)))
        if len(told) == TESTS_TOLD:
            break
    return told
