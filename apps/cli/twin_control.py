"""Reading a branch's change and running its control twin (ADR-0025).

``nightplay twin`` judges a branch, then asks what the branch's diff says. Texts the
diff replaced are put to the comparison itself (core/twin/echo.py). For a change that
only tuned numbers and still shows strong differences nothing explains, this module
makes the control: a checkout of the base with the same numbers moved the other way,
run through the runs in question. What the control shows too is taken out of the
branch's open differences (core/twin/control.py).

Nothing is added to the game's repository: the control is an edit of a detached
checkout's files, which the next checkout of that folder undoes.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from apps.cli.godot_project import GodotProject
from apps.cli.twin_steps import PassContext, Preparer, UnmeasurableError, checkout, observe
from core.i18n import Msg, t
from core.model import FileChange, Workspace
from core.ports import ChangesPort, ClockPort, WorkspaceError, WorkspacePort
from core.twin import (
    BranchTwin,
    Change,
    Edit,
    Envelope,
    NoiseMask,
    Unit,
    apply_edits,
    judge,
    read_change,
    settle,
)

CONTROL_SUFFIX = "-control"  # the folder of a branch's control, next to the branch's own


@dataclass(frozen=True)
class ControlSetup:
    """What a control pass needs that is the same for every branch."""

    spaces: WorkspacePort
    prepare: Preparer
    base: str  # the base's ref
    reference: Mapping[str, Unit]  # the base's runs
    mask: NoiseMask
    clock: ClockPort
    environ: Mapping[str, str]


def read_files(
    reader: ChangesPort | None, base: str, branch: str, notes: list[str]
) -> tuple[FileChange, ...] | None:
    """The files the branch changed; None when there is nothing to read them with."""
    if reader is None:
        return None
    try:
        return reader.changes(base, branch)
    except WorkspaceError as error:
        notes.append(t(Msg.TWIN_NOTE_CHANGE_UNREAD, detail=str(error)))
        return None


def read_declared(files: tuple[FileChange, ...] | None) -> Change | None:
    """What the branch's diff is made of; None when it could not be read."""
    return read_change(files) if files is not None else None


def run_control(
    row: BranchTwin,
    edits: Sequence[Edit],
    setup: ControlSetup,
    context: PassContext,
) -> BranchTwin:
    """``row`` with what its control twin shows too explained.

    The control runs only the runs that still have a strong difference nothing explains.
    """
    wanted = frozenset(finding.run for finding in row.findings if finding.open_keys)
    started = setup.clock.monotonic()
    name = row.branch.replace("/", "-") + CONTROL_SUFFIX
    try:
        space, project = checkout(
            setup.spaces, _editing(setup.prepare, edits), setup.base, setup.environ, name
        )
    except UnmeasurableError as error:
        return replace(row, notes=(*row.notes, t(Msg.TWIN_NOTE_CONTROL_FAILED, detail=str(error))))
    done = observe(replace(context, only=wanted, checkpoints=True), project, space.path)
    reference = {run: unit for run, unit in setup.reference.items() if run in wanted}
    control = judge("control", space.commit, reference, done.units, setup.mask, every_test=True)
    envelope = Envelope.of(control)
    note = t(
        Msg.TWIN_NOTE_CONTROL,
        edits=", ".join(f"{edit.was} → {edit.text}" for edit in edits),
        runs=control.compared,
        seconds=round(setup.clock.monotonic() - started),
        keys=len(envelope.keys) + sum(len(keys) for keys in envelope.per_run.values()),
    )
    settled = settle(row, envelope, control)
    return replace(settled, notes=(*settled.notes, note))


def _editing(prepare: Preparer, edits: Sequence[Edit]) -> Preparer:
    """``prepare`` after the edits are written into the fresh checkout."""

    def run(workspace: Workspace, project: GodotProject, log_dir: Path) -> None:
        write_edits(workspace.path, edits)
        prepare(workspace, project, log_dir)

    return run


def write_edits(root: Path, edits: Sequence[Edit]) -> None:
    """Make the edits in the files under ``root``. Raises UnmeasurableError when they do not fit."""
    by_path: dict[str, list[Edit]] = {}
    for edit in edits:
        by_path.setdefault(edit.path, []).append(edit)
    for path, own in by_path.items():
        file = root / path
        try:
            text = file.read_bytes().decode("utf-8")
            file.write_bytes(apply_edits(text, own).encode("utf-8"))
        except (OSError, UnicodeDecodeError, ValueError) as error:
            raise UnmeasurableError(f"{path}: {error}") from error
