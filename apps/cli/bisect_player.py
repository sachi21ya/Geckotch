"""The game side of ``nightplay bisect run`` on Godot (ADR-0067, ADR-0068).

Each checkout of the chain is prepared as twin prepares its own (the add-on synced, the
game imported). The tip is explored and its first failure shrunk to a repro. A version
"reproduces" when the oracle, played ``repeat`` times there, shows the same failure every
time: the repro replayed (``execute_replay``), or the scenario run (``run_verify``) with
the same watcher, name and scene. For the commit found, its changed functions and lines
get marks (ADR-0056, 0057), the oracle is played once, and the marks it passed are
counted; the files are put back afterwards.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from adapters.device_godot.check_script import script_parses
from adapters.device_godot.twin import read_hits
from apps.cli.bisect import Failure, LineReach, Oracle, PlayError
from apps.cli.explore import ExploreOptions, ExploreRun, execute_replay, run_explore
from apps.cli.godot_project import ProjectError, godot_preparer, load_godot_project
from apps.cli.run import ExitCode
from apps.cli.twin_replay import Marking, mark_changes
from apps.cli.twin_steps import Recorder
from apps.cli.verify import VerifyOptions, run_verify
from core.explore.model import Signature
from core.model import FailureKind, FileChange, Workspace
from core.schema import DefinitionError
from core.twin import changed_functions
from core.verifier import Category, Status

SCENARIOS = "scenarios"
# Not the game's failure: the machine was slow or the environment broke (G7, ADR-0021).
NOT_THE_GAME = frozenset(
    {FailureKind.TOTAL_TIMEOUT, FailureKind.ENVIRONMENT, FailureKind.PROBE_NOT_READY}
)


class GodotPlayer:
    def __init__(
        self,
        clone: Path,
        *,
        runs: int,
        seed: int | None,
        repeat: int,
        echo: Callable[[str], None],
        environ: Mapping[str, str],
    ) -> None:
        self._prepare = godot_preparer(clone)
        self._runs = runs
        self._seed = seed
        self._repeat = repeat
        self._echo = echo
        self._environ = environ

    def prepare(self, folder: Path) -> None:
        try:
            project = load_godot_project(folder, self._environ)
        except (ProjectError, DefinitionError) as error:
            raise PlayError(str(error)) from error
        self._prepare(Workspace(folder, ""), project, folder.parent / f"{folder.name}-prepare")

    def known(self, folder: Path) -> frozenset[tuple[int, Signature]]:
        options = ExploreOptions(
            folder, runs=self._runs, seed=self._seed, keep_going=True, shrink=False
        )
        run = self._run(options)
        return frozenset(
            (result.trial.index, Signature.of(finding))
            for result in run.found
            for finding in result.findings
        )

    def explore(self, folder: Path, known: frozenset[tuple[int, Signature]]) -> Path | None:
        options = ExploreOptions(folder, runs=self._runs, seed=self._seed, known=known, shrink=True)
        return self._run(options).repro

    def _run(self, options: ExploreOptions) -> ExploreRun:
        said: list[str] = []

        def echo(line: str) -> None:
            said.append(line)
            self._echo(line)

        run = run_explore(options, echo=echo, environ=self._environ)
        if run.code not in (ExitCode.OK, ExitCode.FAILED):
            raise PlayError(said[-1] if said else f"explore ended with {run.code}")
        return run

    def scenarios(self, folder: Path) -> tuple[str, ...]:
        try:
            glue = load_godot_project(folder, self._environ).glue
        except (ProjectError, DefinitionError) as error:
            raise PlayError(str(error)) from error
        found = []
        for file in sorted((glue / SCENARIOS).glob("*.yaml")):
            for line in file.read_text(encoding="utf-8").splitlines():
                if line.startswith("id:"):
                    found.append(line[3:].strip().strip("\"'"))
                    break
        return tuple(found)

    def verify(self, folder: Path, scenario: str) -> Failure | None:
        return self._verify(folder, scenario, None)

    def _verify(self, folder: Path, scenario: str, factory: Recorder | None) -> Failure | None:
        options = VerifyOptions(folder, scenarios=(scenario,))
        run = run_verify(options, echo=self._echo, factory=factory, environ=self._environ)
        for report in run.reports:
            if report.test_id != scenario or report.outcome.status is not Status.FAILED:
                continue
            if report.outcome.category is Category.ENVIRONMENT:
                return None
            failure = report.attempts[-1].result.failure if report.attempts else None
            if failure is None or failure.kind in NOT_THE_GAME:
                return None
            if failure.kind is FailureKind.WATCHER:
                watcher, name = failure.data.get("watcher"), failure.data.get("name")
                if not isinstance(watcher, str) or not isinstance(name, str):
                    watcher, name = FailureKind.WATCHER.value, failure.detail[:80]
            else:
                watcher, name = failure.kind.value, failure.step_id or failure.detail[:80]
            scene = failure.data.get("scene")
            return watcher, name, scene if isinstance(scene, str) else failure.screen
        return None

    def reproduces(self, folder: Path, oracle: Oracle) -> bool | None:
        if oracle.kind == "scenario":
            assert oracle.scenario is not None
            return all(
                self.verify(folder, oracle.scenario) == oracle.signature
                for _ in range(self._repeat)
            )
        assert oracle.repro is not None
        try:
            code = execute_replay(
                oracle.repro,
                repeat=self._repeat,
                echo=self._echo,
                project_dir=folder,
                environ=self._environ,
            )
        except (ProjectError, DefinitionError, OSError) as error:
            self._echo(str(error))
            return None
        if code == ExitCode.OK:
            return True
        return False if code == ExitCode.FAILED else None

    def lines(self, folder: Path, oracle: Oracle, changes: Sequence[FileChange]) -> LineReach:
        project = load_godot_project(folder, self._environ)
        done = Marking()
        recorder = Recorder(None)
        try:
            mark_changes(
                changed_functions(changes).functions,
                changes,
                project.game,
                folder,
                lambda game, res: script_parses(project.executable, game, res),
                done,
            )
            if any(line.mark is not None for line in done.lines):
                if oracle.kind == "scenario":
                    assert oracle.scenario is not None
                    self._verify(folder, oracle.scenario, recorder)
                else:
                    assert oracle.repro is not None
                    execute_replay(
                        oracle.repro,
                        repeat=1,
                        echo=self._echo,
                        project_dir=folder,
                        factory=recorder,
                        environ=self._environ,
                    )
        finally:
            for file, data in done.originals.items():
                file.write_bytes(data)
        passed: set[str] = set()
        for log_dir in recorder.take():
            passed |= read_hits(log_dir) or frozenset()
        marked = [line.mark for line in done.lines if line.mark is not None]
        return LineReach(len(done.lines), len(marked), sum(mark in passed for mark in marked))
