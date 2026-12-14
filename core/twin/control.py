"""The control twin of a tuned number: the same dial turned the other way (ADR-0025).

A game reacts to a small change of a number in ways nobody can foretell from the diff:
walk five percent faster and the player turns round three times instead of four, and
the pay of the night changes. That is not a sign that the new value is wrong. It is
what touching this dial does. As with a placebo in a drug trial, the harm that belongs
to the new value is what a sham change of the same dial does *not* show.

So for a change that only replaces numbers, each by less than half of itself, NightPlay
makes the sham itself: the base with every replaced number moved the other way by as
much (2.1 -> 2.2 gives 2.0). The keys the sham differs strongly on, against the base,
are the dial's reach (the envelope). A strong difference of the real change on a key
inside the reach is explained; one outside it is not.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from decimal import Decimal

from core.twin.change import Change, ChangeKind
from core.twin.compare import generalize, run_scoped
from core.twin.report import BranchTwin, RunFinding

# A number moved by more than this share of itself is not tuned but replaced.
MAX_RELATIVE_STEP = Decimal("0.5")
_PLAIN = re.compile(r"\d+(?:\.(\d+))?")


@dataclass(frozen=True)
class Edit:
    """Put ``text`` where characters ``start``..``end`` of a line are (lines from 1)."""

    path: str
    line: int
    start: int
    end: int
    text: str
    was: str = ""  # what is expected there now; checked when given


def control_edits(change: Change) -> tuple[Edit, ...]:
    """The edits that make the base the control of ``change``; none when it has no control.

    A control needs a change that says what it does (numbers replaced, nothing
    structural) and numbers that can be mirrored: written plainly, not zero, moved by
    at most half of themselves, at a known place in their line.
    """
    if change.kind is not ChangeKind.REVALUE or not change.numbers:
        return ()
    edits: list[Edit] = []
    for revalue in change.numbers:
        mirrored = _mirrored(revalue.old, revalue.new)
        if mirrored is None or revalue.start < 0:
            return ()
        edits.append(
            Edit(revalue.path, revalue.line, revalue.start, revalue.end, mirrored, revalue.old)
        )
    return tuple(edits)


def _mirrored(old: str, new: str) -> str | None:
    """``old`` moved as far as ``new`` went, the other way, written as they are written."""
    was = _PLAIN.fullmatch(old)
    now = _PLAIN.fullmatch(new)
    if was is None or now is None:
        return None
    a, b = Decimal(old), Decimal(new)
    if a == 0 or abs(b - a) > MAX_RELATIVE_STEP * abs(a):
        return None
    places = max(len(was.group(1) or ""), len(now.group(1) or ""))
    return f"{a - (b - a):.{places}f}"


def apply_edits(text: str, edits: Iterable[Edit]) -> str:
    """One file's text with the edits made (all of them are edits of this file).

    Raises ValueError when the text is not the one an edit was made for.
    """
    lines = text.splitlines(keepends=True)
    # From the right, so that an edit does not move the place of the next one.
    for edit in sorted(edits, key=lambda e: (e.line, e.start), reverse=True):
        line = lines[edit.line - 1] if 0 < edit.line <= len(lines) else ""
        if edit.was and line[edit.start : edit.end] != edit.was:
            raise ValueError(f"{edit.path}:{edit.line}: {edit.was!r} is not written there")
        lines[edit.line - 1] = line[: edit.start] + edit.text + line[edit.end :]
    return "".join(lines)


@dataclass(frozen=True)
class Envelope:
    """The keys a control differs strongly on: what touching the dial changes."""

    keys: frozenset[str] = frozenset()  # generalized, whatever the run
    # Keys that speak of their own run (a test's status and asserts), by run.
    per_run: Mapping[str, frozenset[str]] = field(default_factory=dict)

    @staticmethod
    def of(control: BranchTwin) -> Envelope:
        """From the control judged against the base, every test of every script."""
        keys: set[str] = set()
        per_run: dict[str, frozenset[str]] = {}
        for finding in control.findings:
            own = {key for key in finding.strong_keys if run_scoped(key)}
            keys |= {generalize(key) for key in finding.strong_keys if key not in own}
            if own:
                per_run[finding.run] = frozenset(own)
        return Envelope(frozenset(keys), per_run)

    def listed(self) -> tuple[str, ...]:
        """Every key of the envelope, for the record: ``key`` or ``run key``."""
        own = [f"{run} {key}" for run, keys in self.per_run.items() for key in keys]
        return tuple(sorted(self.keys) + sorted(own))

    def covers(self, run: str, key: str) -> bool:
        if run_scoped(key):
            return key in self.per_run.get(run, frozenset())
        return generalize(key) in self.keys


def settle(row: BranchTwin, envelope: Envelope, control: BranchTwin | None = None) -> BranchTwin:
    """``row`` with the open keys the control shows too taken out."""
    findings = tuple(_settled(finding, envelope) for finding in row.findings)
    return replace(
        row,
        findings=findings,
        control_keys=envelope.listed(),
        control=control,
    )


def _settled(finding: RunFinding, envelope: Envelope) -> RunFinding:
    still = tuple(key for key in finding.open_keys if not envelope.covers(finding.run, key))
    explained = len(finding.open_keys) - len(still)
    return replace(finding, open_keys=still, controlled=finding.controlled + explained)
