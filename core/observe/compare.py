"""Expectation-free AI tests (ADR-0059): what a branch's run observed against the base's.

An AI writes tests that print the values they look at (``OBSERVE <key> <json>``, from
``ai_tests/np_observe.gd``) instead of asserting them. The base runs three times: the
values all three show alike are the baseline, less every name (a key up to its first ``.``,
``/`` or ``[``) one of whose values the base did not repeat (ADR-0060). A branch's run is
found when it shows another value for one of them, or loses it, when a test fails that
passed in every base run, or when it does not run at all. What the diff explains (numbers
alone tuned, a text put in a text's place; ADR-0042, ADR-0025; nothing the game runs
changed, ADR-0060) is told, not found. A branch is found when all its runs show the same
thing (``found_in_all``).
"""

from __future__ import annotations

import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass

from core.observe.align import align as align_lists
from core.twin.change import Change, ChangeKind

OBSERVE = "OBSERVE\t"
# An entry test's run (ADR-0086): where its tape diverged before the entry frame, or null.
TAPE_KEY = "np.tape.diverged_at"
# A shaken replay (ADR-0086 addendum, core/tape/perturb.py): its last state, one value
FINAL_KEY = "np.tape.final"
TAPE_PREFIX = "np.tape."  # each of these is judged on its own, not by its name's group
# Each value that differed in the print where it diverged: <key>\t<recorded>\t<replayed>, as
# JSON (PM 11/28: a changed sound's name; ADR-0096 addendum). Not a value the tests observed.
TAPE_VALUE = "NP_TAPE_VALUE\t"
_NAME_END = re.compile(r"[./\[]")
# The scene sweep (core/observe/sweep.py): sweep|<scene>|<tree, errors, crashed or opened>
SWEEP = "sweep|"
# The sounds a run started (ADR-0096): sounds/<player's node path>, one name each
SOUNDS = "sounds/"


def group(key: str) -> str:
    """The name a key was observed under: the key up to its first ``.``, ``/`` or ``[``; a
    sweep's key, its scene and which of the scene's parts (each judged on its own)."""
    if key.startswith(SOUNDS):
        return key
    if key.startswith(SWEEP):
        scene, _, rest = key[len(SWEEP) :].partition("|")
        return f"{SWEEP}{scene}|{rest.split('/', 1)[0]}"
    return _NAME_END.split(key, maxsplit=1)[0]


@dataclass(frozen=True)
class ObservedRun:
    values: dict[str, str]  # key -> the value as JSON text
    tests: dict[str, bool]  # test -> passed
    ran: bool  # it printed a test line or a value, and ended by itself
    # (key, recorded, replayed) where its tape diverged (TAPE_VALUE lines)
    tape_values: tuple[tuple[str, str, str], ...] = ()
    exit_code: int | None = None  # how it ended (None: stopped at the time limit)
    late_tests: frozenset[str] = frozenset()  # tests said after its last value (ADR-0132)


def parse_run(text: str, exit_code: int | None) -> ObservedRun:
    """One run's output; ``exit_code`` None when it was stopped (a time limit)."""
    values: dict[str, str] = {}
    tests: dict[str, bool] = {}
    tape_values: list[tuple[str, str, str]] = []
    late: set[str] = set()
    for line in text.splitlines():
        line = line.rstrip("\r")
        if line.startswith(TAPE_VALUE):
            parts = line.split("\t")
            if len(parts) == 4:
                tape_values.append((parts[1], parts[2], parts[3]))
        elif line.startswith(OBSERVE):
            parts = line.split("\t", 2)
            if len(parts) == 3:
                values[parts[1]] = parts[2]
                late.clear()
        elif line.startswith("PASS "):
            tests[line[5:].strip()] = True
            late.add(line[5:].strip())
        elif line.startswith("FAIL "):
            tests[line[5:].split(":", 1)[0].strip()] = False
            late.add(line[5:].split(":", 1)[0].strip())
    ran = exit_code is not None and bool(values or tests)
    return ObservedRun(values, tests, ran, tuple(tape_values), exit_code, frozenset(late))


@dataclass(frozen=True)
class Baseline:
    values: dict[str, str]  # what every base run showed alike, in steady names only
    passing: frozenset[str]  # tests that passed in every base run
    unsteady: tuple[str, ...]  # keys left out: shown otherwise or not at all, or of such a name
    ran: bool  # every base run ran
    order: tuple[
        str, ...
    ] = ()  # every key the base showed, in the order its runs first showed them
    endings: frozenset[int | None] = frozenset()  # how the base runs ended (ADR-0132)

    @classmethod
    def of(
        cls,
        runs: Sequence[ObservedRun],
        known_unsteady: Collection[str] = (),
        *,
        by_key: bool = False,
    ) -> Baseline:
        """``known_unsteady``: keys that wavered in some base of this game before (its list,
        PM 11/30 Q11): left out with their names as the base's own wavering keys are.
        ``by_key``: only the keys that wavered are left out, not their names (Unity's D, where
        a Play test's end value wavered and its differences did not; ADR-0162 addendum 1)."""
        keys = set().union(*(run.values for run in runs)) if runs else set()
        alike = {
            key: runs[0].values[key]
            for key in keys
            if all(key in run.values and run.values[key] == runs[0].values[key] for run in runs)
        }
        # A test that shows one value otherwise in a base run often shows others otherwise
        # in a later run (ADR-0060): its whole name is left out.
        shaken = bool(runs) and all(_shaken(run.values) for run in runs)
        if not shaken and any(_diverged(run.values) for run in runs):
            # A base whose tape did not reach the entry frame: the book did not run (ADR-0086).
            # A shaken one always leaves its recording: its last state is what is compared.
            return cls(values={}, passing=frozenset(), unsteady=tuple(sorted(keys)), ran=False)
        wavered = (keys - set(alike)) | set(known_unsteady)
        if by_key:
            steady = {key: value for key, value in alike.items() if key not in wavered}
        else:
            shaky = {_group(key) for key in wavered}
            steady = {key: value for key, value in alike.items() if _group(key) not in shaky}
        tests = set().union(*(run.tests for run in runs)) if runs else set()
        passing = frozenset(t for t in tests if all(run.tests.get(t) is True for run in runs))
        order = tuple(dict.fromkeys(key for run in runs for key in run.values))
        return cls(
            values=steady,
            passing=passing,
            unsteady=tuple(sorted(keys - set(steady))),
            ran=bool(runs) and all(run.ran for run in runs),
            order=order,
            endings=frozenset(run.exit_code for run in runs),
        )


@dataclass(frozen=True)
class Difference:
    key: str
    base: str
    branch: str | None  # None: the branch no longer shows it


@dataclass(frozen=True)
class ObservedVerdict:
    differences: tuple[Difference, ...]  # those the diff does not explain
    failed: tuple[str, ...]  # tests that passed in every base run and fail here
    not_run: bool  # the base ran and this did not
    explained: tuple[Difference, ...] = ()
    tuned: tuple[str, ...] = ()  # a change of numbers alone: told, not found (ADR-0042)
    # (key, recorded, replayed) where the run's tape diverged: what the divergence changed
    tape_values: tuple[tuple[str, str, str], ...] = ()
    # Cut short (ADR-0132): it lost only values the base showed after every value it still shows,
    # with no other difference and no failed test. How it ended, and how the base runs ended.
    cut: bool = False
    ending: int | None = None
    base_endings: frozenset[int | None] = frozenset()

    @property
    def found(self) -> bool:
        if self.tuned and not self.failed and not self.not_run:
            return False
        return bool(self.differences or self.failed or self.not_run)


def judge(
    base: Baseline,
    branch: ObservedRun,
    change: Change | None = None,
    *,
    tests_only: bool = False,
    align: bool = False,
) -> ObservedVerdict:
    """``tests_only``: the values are not looked at (AI tests that assert, judged the same way).
    ``align``: lists with items added or removed are compared after aligning their items
    (Unity's D, ADR-0162 addendum 2; core/observe/align.py)."""
    not_run = base.ran and not branch.ran
    # A test every base run passed and that fails here, or no longer says how it went.
    failed = tuple(sorted(t for t in base.passing if branch.tests.get(t) is not True))
    if not branch.ran:
        failed = ()
    differences = [
        Difference(key, value, branch.values.get(key))
        for key, value in sorted(base.values.items())
        if branch.ran and not tests_only and branch.values.get(key) != value
    ]
    if align and differences:
        aligned = align_lists([(d.key, d.base, d.branch) for d in differences],
                              base.values, branch.values)  # fmt: skip
        differences = [Difference(key, was, now) for key, was, now in aligned]
    if base.ran and _diverged(branch.values) and not _shaken(branch.values):
        # Its tests ran in another state than the base's: the divergence is the one
        # difference (ADR-0086, PM 11/26).
        failed = ()
        differences = [Difference(TAPE_KEY, base.values.get(TAPE_KEY, "null"),
                                  branch.values[TAPE_KEY])]  # fmt: skip
    texts = change.texts if change is not None and change.kind is ChangeKind.REVALUE else ()
    silent = change is not None and change.kind is ChangeKind.SILENT
    explained = [d for d in differences if silent or _explained(d, texts)]
    open_ = [d for d in differences if d not in explained]
    tuned = change.tuned if change is not None else ()
    diverged = base.ran and _diverged(branch.values)
    shown = tuple(open_) if not tuned else tuple(differences)
    return ObservedVerdict(
        differences=shown,
        failed=failed,
        not_run=not_run,
        explained=tuple(explained),
        tuned=tuned,
        tape_values=branch.tape_values if diverged else (),
        cut=not not_run and _cut(base, branch, shown, failed),
        ending=branch.exit_code,
        base_endings=base.endings,
    )


def _cut(base: Baseline, branch: ObservedRun, differences: Sequence[Difference],
         failed: Sequence[str]) -> bool:  # fmt: skip
    """It only lost things (ADR-0132): every difference a value gone, every failed test one that
    printed no line or said after the run's last value when values were lost (a runner's own
    whole-run limit fails the test it is in and says the rest without values: spf in a trial,
    run 1); and the losses came after everything it still shows, or it ended as one of the base
    runs that did not all end alike did (gof: a crash the base has too)."""
    late = branch.late_tests if differences else frozenset()  # a failure with nothing lost is found
    said = [t for t in failed if t in branch.tests and t not in late]
    if any(d.branch is not None for d in differences) or said:
        return False
    if not differences and not failed:
        return False
    if len(base.endings) > 1 and branch.exit_code in base.endings:
        return True
    place = {key: i for i, key in enumerate(base.order)}
    last = max((place[key] for key in branch.values if key in place), default=-1)
    return all(place.get(d.key, -1) > last for d in differences)


def _diverged(values: dict[str, str]) -> bool:
    """A run from a tape that did not reach its entry frame as recorded (ADR-0086)."""
    return values.get(TAPE_KEY, "null") != "null"


def _explained(difference: Difference, texts: Sequence[tuple[str, str]]) -> bool:
    """The base's value with the diff's texts put in their places is the branch's."""
    if difference.branch is None or not texts:
        return False
    value = difference.base
    for old, new in texts:
        value = value.replace(old, new)
    return value == difference.branch


def wobbling(runs: Sequence[ObservedRun]) -> set[str]:
    """The keys the runs do not all show alike: what a game's list of wavering keys gathers."""
    keys = set().union(*(run.values for run in runs)) if runs else set()
    return {k for k in keys if any(run.values.get(k) != runs[0].values.get(k) for run in runs)}


def found_in_all(verdicts: Sequence[ObservedVerdict]) -> bool:
    """A branch is found when every run of it shows the same thing (ADR-0060).

    The same key with the same other value (or gone), the same test failed, or no run ran.
    Runs that are each found for different things are what an unsteady test does.
    """
    if not verdicts:
        return False
    if all(verdict.not_run for verdict in verdicts):
        return True
    if not all(verdict.found for verdict in verdicts):
        return False
    if all(verdict.cut for verdict in verdicts):
        # Runs that only lost their last values (ADR-0132): a run cut by its time limit, or a
        # game that crashes now and then, ends as its base does or as no other run does. Found
        # only when every base run ended alike, every branch run ended alike, and otherwise.
        endings = {verdict.ending for verdict in verdicts}
        base = verdicts[0].base_endings
        if not (len(base) == 1 and len(endings) == 1 and endings != set(base)):
            return False
    shown = set.intersection(*({(d.key, d.branch) for d in v.differences} for v in verdicts))
    failed = set.intersection(*(set(verdict.failed) for verdict in verdicts))
    return bool(shown or failed)


def _shaken(values: dict[str, str]) -> bool:
    """A run of a shaken replay: it carries its last state (the measurer 11/27)."""
    return FINAL_KEY in values


def _group(key: str) -> str:
    """The name a key is left out with when it wavers; np.tape.* values one by one."""
    return key if key.startswith(TAPE_PREFIX) else group(key)
