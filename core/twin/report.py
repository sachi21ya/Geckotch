"""Judge a changed version against the base, run by run (ADR-0022; the table: table.py)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum

from core.twin.compare import (
    RUN_END,
    TEST_STATUS,
    NoiseMask,
    RunDiff,
    compare,
    compare_segments,
)
from core.twin.coverage import KeyCount
from core.twin.defaults import restore
from core.twin.echo import echo_pair
from core.twin.grade import DEFAULT_STALL_FRAMES, Evidence, Graded, Shape, grade
from core.twin.hits import ReplayReach
from core.twin.reach import Reach
from core.twin.trace import Segment, Trace

TEST_PREFIX = "test/"  # runs that are tests of the game
DEFAULT_EVIDENCE = 6

# One thing both versions did with the same plan: a run's trace, or one test of a
# marked trace (the game's own tests).
type Unit = Trace | Segment

STRUCTURAL = "structural"  # ChangeKind.STRUCTURAL, as BranchTwin.change holds it


class Verdict(StrEnum):
    """What a branch is reported as (ADR-0025)."""

    NONE = "none"  # no outcome changed
    INTENDED = "intended"  # the outcome changed, and the change itself says so
    SUSPECT = "suspect"  # something changed that nothing explains: a suspected bug
    TUNING = "tuning"  # the outcome changed, and the change only put numbers in (ADR-0042)


@dataclass(frozen=True)
class RunFinding:
    run: str
    shape: Shape
    frame: int  # the first frame anything differed
    keys: int  # how many keys differ
    evidence: tuple[Evidence, ...]  # the strongest few
    # A test of the game that passed on the base and does not now. The game's own
    # asserts noticed: that is the tests' find, not the comparison's.
    failed_test: bool = False
    # Every key whose difference is strong (the evidence above is cut to a few).
    strong_keys: tuple[str, ...] = ()
    # The strong keys nothing explains (ADR-0025). Without a change to read they are
    # all open. ``echoed``: how many the texts the change wrote explain; ``controlled``:
    # how many the control twin of a tuned number shows too.
    open_keys: tuple[str, ...] = ()
    echoed: int = 0
    controlled: int = 0
    # Keys that only drift, where an amount that changes during the run took other
    # values (core/twin/grade.py). Not strong, but see BranchTwin.moved.
    moving_keys: tuple[str, ...] = ()
    # (key, how many of the branch's reruns showed it again), ADR-0119; () when not rerun.
    seen: tuple[tuple[str, int], ...] = ()


@dataclass(frozen=True)
class BranchTwin:
    branch: str
    commit: str
    compared: int  # runs both versions have a trace for
    unpaired: tuple[str, ...]  # runs of the base the other has no usable trace for
    findings: tuple[RunFinding, ...]  # strongest first
    duration_s: float = 0.0
    notes: tuple[str, ...] = ()
    # Tests that differ after another test of the same process already did. What they
    # show may be left over from that one (counters, the generator), so they do not count.
    later: int = 0
    # What the watchers nobody writes for a game (error, missing, crash, stall) showed in
    # this version's runs and in none of the base's.
    watchers: tuple[str, ...] = ()
    # What the diff is made of ("silent", "revalue", "structural"); "" when not read.
    change: str = ""
    # The keys the control twin differs strongly on (its envelope), when one was run,
    # and the control itself as it was judged against the base.
    control_keys: tuple[str, ...] = ()
    control: BranchTwin | None = None
    # Runs that differed strongly once and, run again, did not (core/twin/confirm.py):
    # their findings are not among the findings above.
    unrepeated: tuple[str, ...] = ()
    # What a change of numbers alone tuned, "path:line old → new" (ADR-0042); () otherwise.
    tuned: tuple[str, ...] = ()
    # Which of the functions the branch changed a replay of its play passed (ADR-0056).
    hits: ReplayReach | None = None
    # How many times the runs behind its open findings were run again for the count (ADR-0119).
    reruns: int = 0

    @property
    def shape(self) -> Shape:
        return self.findings[0].shape if self.findings else Shape.NONE

    @property
    def strong(self) -> int:
        return sum(finding.shape.strong for finding in self.findings)

    @property
    def found(self) -> bool:
        """Something happened differently, not only later or by another amount."""
        return self.shape.strong

    @property
    def found_by_watcher(self) -> bool:
        return bool(self.watchers)

    @property
    def found_unasserted(self) -> bool:
        """Found in a run where no test of the game failed: nothing asserted it."""
        return any(f.shape.strong and not f.failed_test for f in self.findings)

    @property
    def unexplained(self) -> tuple[RunFinding, ...]:
        """The findings that keep this version from being reported as an intended change."""
        return tuple(finding for finding in self.findings if finding.open_keys)

    @property
    def moved(self) -> tuple[RunFinding, ...]:
        """Findings where amounts took another course, in a change of the code itself.

        A change that tuned a number says by itself that amounts will move, and the
        same goes for no change that was read. A change of the code's structure says
        nothing of the kind: when what moves in the game then moves differently,
        nothing explains it (ADR-0031).
        """
        if self.change != STRUCTURAL:
            return ()
        return tuple(finding for finding in self.findings if finding.moving_keys)

    @property
    def verdict(self) -> Verdict:
        if self.watchers:
            return Verdict.SUSPECT
        failed_test = any(finding.failed_test for finding in self.unexplained)
        if self.tuned and (self.found or self.unexplained) and not failed_test:
            # Numbers alone: what they change is reported, with the values, not suspected.
            # A test of the game that fails now, and that nothing explains, still says
            # "wrong", as a watcher does.
            return Verdict.TUNING
        if self.unexplained or self.moved:
            return Verdict.SUSPECT
        return Verdict.INTENDED if self.found else Verdict.NONE

    @property
    def suspect_without_tests(self) -> bool:
        """A suspected bug even when the pass or fail of the game's tests is not used."""
        if self.verdict is Verdict.TUNING:
            return False
        unasserted = any(not f.failed_test for f in (*self.unexplained, *self.moved))
        return bool(self.watchers) or unasserted


@dataclass(frozen=True)
class TwinResult:
    stamp: str
    nightplay_commit: str
    base: str
    base_commit: str
    runs: int  # explore runs per version
    noise: NoiseMask
    self_check: BranchTwin | None  # the base's third pass, judged like a branch
    branches: tuple[BranchTwin, ...]
    notes: tuple[str, ...] = field(default_factory=tuple)
    unsteady: tuple[str, ...] = ()  # runs not judged: the base does not repeat them
    keys: KeyCount | None = None  # what the base wrote, and how much of it was noise
    # The import logs set aside before an import was run again, one per retry (ADR-0041).
    retried_imports: tuple[str, ...] = ()
    # The scenes the base's explore runs were in (ADR-0049); None when there were none.
    reach: Reach | None = None


def unsteady_runs(mask: NoiseMask, self_check: BranchTwin | None) -> frozenset[str]:
    """Runs the base itself does not repeat, which are not judged in any branch.

    A run the base ran to different lengths, and a run whose third pass still differs
    from the first two once the noise is out. Whatever such a run shows in a branch,
    the base alone can show it too.
    """
    shaky = {run for run, keys in mask.per_run.items() if RUN_END in keys}
    if self_check is not None:
        shaky |= {finding.run for finding in self_check.findings}
    return frozenset(shaky)


def learn_noise(first: Mapping[str, Unit], second: Mapping[str, Unit]) -> NoiseMask:
    """What two passes of the same version disagree on."""
    diffs = {
        run: _diff(*restore(first[run], second[run]))
        for run in first
        if run in second and _usable(first[run]) and _usable(second[run])
    }
    return NoiseMask.learn(diffs)


def judge(
    branch: str,
    commit: str,
    base: Mapping[str, Unit],
    other: Mapping[str, Unit],
    mask: NoiseMask | None = None,
    *,
    stall_frames: int = DEFAULT_STALL_FRAMES,
    evidence_limit: int = DEFAULT_EVIDENCE,
    duration_s: float = 0.0,
    notes: tuple[str, ...] = (),
    texts: Sequence[tuple[str, str]] = (),
    every_test: bool = False,
    changed: frozenset[str] = frozenset(),
) -> BranchTwin:
    """Compare every run of ``other`` with the base's.

    ``texts``: the (old, new) texts the change replaced; a strong difference that is
    only the new text in the old one's place is explained (core/twin/echo.py).
    ``every_test``: also judge the tests after the first one that differs in a script.
    ``changed``: the files the change touched (repository paths). A game test whose own file
    is among them explains its values (a trial game 11/27: note.asserts 29 -> 26 in a test the
    commit rewrote), unless it fails now.
    """
    mask = mask or NoiseMask()
    findings: list[RunFinding] = []
    unpaired: list[str] = []
    compared = 0
    later = 0
    differed: set[str] = set()  # processes in which a test already differed in what happened
    for run, ours in base.items():  # tests: in the order they ran
        theirs = other.get(run)
        if theirs is not None and not _usable(ours) and not _usable(theirs):
            continue  # no frame ran in either version (a checkpoint made by a jump alone)
        if theirs is None or not _usable(ours) or not _usable(theirs):
            unpaired.append(run)
            continue
        compared += 1
        ours, theirs = restore(ours, theirs)
        diff = mask.apply(run, _diff(ours, theirs))
        if not diff.keys:
            continue
        process = _process(run)
        if process in differed and not every_test:
            later += 1  # may be left over from the test that differed first: not judged
            continue
        if process is not None:
            differed.add(process)
        graded = _grade(ours, theirs, diff, stall_frames)
        strong = _strong(graded)
        open_keys = strong
        failed_now = any(d.key == TEST_STATUS for d in diff.keys)
        if strong and not failed_now and _rewrote_test(run, changed):
            open_keys = ()  # the change rewrote this test: what it shows is the change's
        elif strong and texts:
            # The base as the change says it reads now; what still differs is unexplained.
            echoed, shown = echo_pair(ours, theirs, texts, {d.key for d in diff.keys})
            left = mask.apply(run, _diff(echoed, shown))
            regraded = _grade(echoed, shown, left, stall_frames)
            open_keys = _strong(regraded)
        finding = RunFinding(
            run,
            graded.shape,
            diff.keys[0].frame,
            len(diff.keys),
            graded.evidence[:evidence_limit],
            failed_test=failed_now,
            strong_keys=strong,
            open_keys=open_keys,
            echoed=max(0, len(strong) - len(open_keys)),
            moving_keys=tuple(e.key for e in graded.evidence if e.moving),
        )
        findings.append(finding)
    findings.sort(key=lambda finding: -finding.shape.rank)
    return BranchTwin(
        branch,
        commit,
        compared,
        tuple(sorted(unpaired)),
        tuple(findings),
        duration_s,
        notes,
        later,
    )


def _strong(graded: Graded) -> tuple[str, ...]:
    """The keys whose difference is strong."""
    return tuple(e.key for e in graded.evidence if e.shape.strong)


def _process(run: str) -> str | None:
    """The process a test ran in (its script): ``test/<script>::<test>`` -> the script."""
    if not run.startswith(TEST_PREFIX) or "::" not in run:
        return None
    return run.split("::", 1)[0]


def _usable(unit: Unit) -> bool:
    """A game that never ran a frame left nothing to compare."""
    return isinstance(unit, Segment) or unit.end > 0


def _diff(base: Unit, other: Unit) -> RunDiff:
    if isinstance(base, Segment) and isinstance(other, Segment):
        return compare_segments(base, other)
    if isinstance(base, Trace) and isinstance(other, Trace):
        return compare(base, other)
    raise TypeError("a run is a trace in both versions, or a test in both")


def _grade(base: Unit, other: Unit, diff: RunDiff, stall_frames: int) -> Graded:
    if isinstance(base, Segment) and isinstance(other, Segment):
        # A test is a closed run: when it took as many frames in both versions, nothing
        # was cut short, and what one version did not do by the end it did not do.
        closed = base.trace.end == other.trace.end
        return grade(
            base.trace,
            other.trace,
            diff,
            base_start=base.start,
            other_start=other.start,
            stall_frames=0 if closed else stall_frames,
        )
    assert isinstance(base, Trace)
    assert isinstance(other, Trace)
    return grade(base, other, diff, stall_frames=stall_frames)


def _rewrote_test(run: str, changed: frozenset[str]) -> bool:
    """Whether ``run`` is a game test (``<file>::<test>``) whose file the change touched.

    By the file's name: the runner names a test by its script's name under its own folder
    (a trial game 11/27: the run test/test_sound.gd, the file game/tests/unit/test_sound.gd)."""
    if "::" not in run or not changed:
        return False
    name = run.split("::", 1)[0].rsplit("/", 1)[-1]
    return any(path.rsplit("/", 1)[-1] == name for path in changed)
