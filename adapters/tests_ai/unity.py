"""VersionPort and AiTestsPort on git and Unity's batch mode (ADR-0161).

The steps of the Godot D for a Unity game: ``git archive`` of the commit (Godot's own export,
engine-free), Unity's import and compile once (``-batchmode -quit``), and the tests run by the
Unity Test Framework (``-runTests``, never with ``-quit``: Unity ends by itself when the tests
are done). The run's answer is read from the NUnit results file, not the exit code (2 is a
failed and an inconclusive test alike; a licence fault has given 0 and 198). The log D reads
is made from it, each test case's OBSERVE lines then its PASS or FAIL, and ``NP_EXIT <code>``
last; Unity's own log is kept beside it (``<log>.unity.log``).

Unity makes its own folders (Library, Temp, ...) in a project: they are taken out of every
exported tree. The first import's Library is copied into the next version's tree before its
import, so that version imports only what changed (the plan's guard against slow imports); its
files are then dated now, so Unity hashes them again rather than trusting their commit dates.
Unity keeps its licence under the person's %APPDATA% and %LOCALAPPDATA%, so, unlike Godot,
it gets the environment as it is.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from collections.abc import Mapping, Sequence
from pathlib import Path

from adapters.tests_ai.version import GodotVersions
from adapters.tests_gut.runner import kill_tree
from core.i18n import Msg, t
from core.loop.codes import END, TIMED_OUT
from core.ports import RunEnvironmentError
from core.ports_loop import Exported, VersionError
from core.unity.log import compile_failed, licence_missing
from core.unity.project import UNITY_OWN, project_dirs
from core.unity.results import ResultsError, ending, logged_values, read_results, run_lines

LIBRARY = "Library"
UNITY_LOG = ".unity.log"  # Unity's own log, beside the one D reads
RESULTS = ".results.xml"
NO_RESULTS = 1  # the run's ending when Unity wrote no results and said 0 all the same
# The AI tests' namespace: only they run, never the game's own tests (ADR-0161)
TEST_FILTER = r"^Geckotch\.AiTests\."


class UnityVersions:
    """``launcher``: what runs before the executable (a test's Python stand-in for Unity)."""

    def __init__(
        self,
        executable: Path,
        environ: Mapping[str, str],
        *,
        platform: str = "EditMode",
        test_filter: str = TEST_FILTER,
        launcher: Sequence[str] = (),
        git: Sequence[str] = ("git",),
    ) -> None:
        self._command = (*launcher, str(executable))
        self._environ = dict(environ)
        self._platform = platform
        self._filter = test_filter
        self._git = tuple(git)
        self._library: Path | None = None  # the last imported version's, copied into the next

    def export(self, repo: Path, ref: str, dest: Path) -> Exported:
        exported = GodotVersions(Path(), self._environ, git=self._git).export(repo, ref, dest)
        for project in self._projects(dest):
            for name in UNITY_OWN:  # committed by mistake: never one version's for another
                shutil.rmtree(_long(project / name), ignore_errors=True)
        return exported

    def project_dirs(self, repo: Path, ref: str) -> list[str]:
        command = [*self._git, "-C", str(repo), "ls-tree", "-r", "--name-only", ref]
        try:
            done = subprocess.run(command, capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", check=False, timeout=600)  # fmt: skip
        except (OSError, subprocess.TimeoutExpired) as error:
            raise VersionError(f"git: {error}") from error
        if done.returncode != 0:
            raise VersionError(f"{repo} {ref}: {done.stderr.strip()}")
        return project_dirs(done.stdout.splitlines())

    def import_once(self, game: Path, log: Path, user_dir: Path, timeout_s: float) -> int | None:
        """Unity's import and compile; the last good import's Library first, when the tree
        has none. ``user_dir`` is not used: Unity's licence is under the person's folders."""
        library = game / LIBRARY
        if self._library is not None and self._library.is_dir() and not library.exists():
            shutil.copytree(_long(self._library), _long(library))
            _touch(game)
        code = self._batch(game, log, timeout_s)
        if code == 0:
            self._library = library
        return code

    def check(
        self, game: Path, script: str, log: Path, user_dir: Path, timeout_s: float
    ) -> int | None:
        """Whether the project with the tests compiles (``script`` is not used: Unity compiles
        the whole project at once): 0, or 1 when a C# error was said; None at the limit."""
        code = self._batch(game, log, timeout_s)
        if code == 0 and compile_failed(_said(log)):
            return 1
        return code

    def run(self, game: Path, script: str, log: Path, user_dir: Path, timeout_s: float) -> int:
        """The AI tests run once: the log D reads, ending ``NP_EXIT <code>``: 0 or 1 from the
        results (a test failed), Unity's own code when it wrote none, 124 at the limit."""
        log.parent.mkdir(parents=True, exist_ok=True)
        own, results = _beside(log, UNITY_LOG), _beside(log, RESULTS)
        results.unlink(missing_ok=True)
        command = [*self._command, "-batchmode", "-projectPath", str(game), "-runTests",
                   "-testPlatform", self._platform, "-testResults", str(results),
                   "-logFile", str(own)]  # fmt: skip
        if self._filter:
            command += ["-testFilter", self._filter]
        code = self._limited(command, own, timeout_s)
        said = _said(own)
        lines, answer = _answer(results, said)
        if code is None:
            answer = TIMED_OUT
        elif answer is None:
            answer = code if code != 0 else NO_RESULTS
        text = "\n".join(lines)
        log.write_text(f"{text}\n{END} {answer}\n" if text else f"{END} {answer}\n",
                       encoding="utf-8")  # fmt: skip
        return answer

    def _batch(self, game: Path, log: Path, timeout_s: float) -> int | None:
        command = [*self._command, "-batchmode", "-nographics", "-quit", "-accept-apiupdate",
                   "-projectPath", str(game), "-logFile", str(log)]  # fmt: skip
        return self._limited(command, log, timeout_s)

    def _limited(self, command: list[str], log: Path, timeout_s: float) -> int | None:
        log.parent.mkdir(parents=True, exist_ok=True)
        try:
            process = subprocess.Popen(command, stdout=subprocess.DEVNULL,
                                       stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                                       env=self._environ)  # fmt: skip
        except OSError as error:
            raise VersionError(t(Msg.UNITY_CANNOT_START, error=str(error))) from error
        try:
            code: int | None = process.wait(timeout=timeout_s)
        except subprocess.TimeoutExpired:
            kill_tree(process)
            code = None
        if licence_missing(_said(log)):
            raise VersionError(t(Msg.UNITY_NO_LICENCE, log=str(log)))
        return code

    def _projects(self, tree: Path) -> list[Path]:
        names = [p.relative_to(tree).as_posix() for p in tree.rglob("ProjectVersion.txt")]
        return [tree / folder for folder in project_dirs(names)]


class UnityAiTests:
    """AiTestsPort on Unity: the AI tests of the game at ``game_dir`` run once (ADR-0161)."""

    def __init__(self, versions: UnityVersions) -> None:
        self._versions = versions

    def run(self, game_dir: Path, log: Path, *, timeout_s: float) -> None:
        try:
            self._versions.run(game_dir, "", log, log.with_suffix(".appdata"), timeout_s)
        except VersionError as error:
            raise RunEnvironmentError(str(error)) from error


def _answer(results: Path, said: str) -> tuple[list[str], int | None]:
    """The lines of the run and its ending from the results file; with none (Unity stopped
    before it wrote one), the values Unity's own log shows and no ending."""
    try:
        cases = read_results(results.read_text(encoding="utf-8-sig", errors="replace"))
    except (OSError, ResultsError):
        return logged_values(said), None
    return run_lines(cases), ending(cases)


def _touch(game: Path) -> None:
    """Every file of the project but Unity's own folders, made newer than the copied Library.
    git archive dates each file at its commit, so a file that changed between two commits of
    one second kept its date and size, and Unity, trusting the Library, kept the old compiled
    code (seen on a real Unity: a value change judged "same"). Newer files are hashed again;
    unchanged contents are not imported again."""
    now = time.time()
    for folder, dirs, files in os.walk(_long(game)):
        if Path(folder) == Path(_long(game)):
            dirs[:] = [name for name in dirs if name not in UNITY_OWN]
        for name in files:
            os.utime(Path(folder) / name, (now, now))


def _said(log: Path) -> str:
    try:
        return log.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _beside(log: Path, suffix: str) -> Path:
    return log.with_name(log.stem + suffix)


def _long(path: Path) -> str:
    """Windows' long form of the path: a Library's files go past 260 characters (ADR-0143)."""
    full = str(path.resolve())
    if os.name != "nt" or full.startswith("\\\\"):
        return full
    return "\\\\?\\" + full
