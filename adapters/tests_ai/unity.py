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

import json
import os
import re
import shutil
import subprocess
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from adapters.tests_ai.unity_store import clear_store, editor_prefs_cleared, locallow, own_company
from adapters.tests_ai.version import GodotVersions
from adapters.tests_gut.runner import kill_tree
from core.i18n import Msg, t
from core.loop.codes import CRASHED, END, RETRIED, TIMED_OUT
from core.ports import RunEnvironmentError
from core.ports_loop import CompileError, Exported, VersionError
from core.unity.log import compile_failed, crashed, licence_missing, project_open
from core.unity.project import UNITY_OWN, project_dirs
from core.unity.results import ResultsError, ending, logged_values, read_results, run_lines

LIBRARY = "Library"
UNITY_LOG = ".unity.log"  # Unity's own log, beside the one D reads
RESULTS = ".results.xml"
VERSION_FILE = Path("ProjectSettings") / "ProjectVersion.txt"
WARM_STAMP = "made-by.json"  # beside a kept Library: what made it
# what a kept Library brings: unpacked packages only; never import results, which miss a change
# in what they depend on (ADR-0161 addendum 13), nor the compile cache (``COMPILED``)
WARM_KEEP = ("PackageCache",)
# the compile cache and what it made: Bee's cache made for another version of a script left a
# scene's MonoBehaviour on that script missing on entering Play, on a real Unity
# (ADR-0161 addendum 14)
COMPILED = ("Bee", "ScriptAssemblies")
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
        store_home: Path | None = None,
        clear_prefs: Callable[[str, str], None] = editor_prefs_cleared,
    ) -> None:
        self._command = (*launcher, str(executable))
        self._environ = dict(environ)
        self._platform = platform
        self._filter = test_filter
        self._git = tuple(git)
        self._library: Path | None = None  # the last imported version's, put into the next
        # LocalLow, where the runs' persistent data goes, and how PlayerPrefs are cleared
        # (adapters/tests_ai/unity_store.py; ADR-0161 addendum 21)
        self._store_home = store_home if store_home is not None else locallow()
        self._clear_prefs = clear_prefs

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
        self.prime(game)
        own_company(game)  # before the first compile: the runs' company (addendum 21)
        try:
            code = self._batch(game, log, timeout_s)
        except UnityCrashError:  # once more on the Library it left (ADR-0161 addendum 13),
            # to a log of its own: the crashed Unity's handler may still hold the first one
            try:
                code = self._batch(game, _beside(log, SECOND_IMPORT), timeout_s)
            except UnityCrashError:  # and once more on no Library (addendum 29): it crashed
                # again on the one the first left (a real measurement, 12/21)
                shutil.rmtree(_long(game / LIBRARY), ignore_errors=True)
                code = self._batch(game, _beside(log, THIRD_IMPORT), timeout_s)
        if code == 0:
            self._library = game / LIBRARY
        return code

    def warm(self, game: Path, home: Path) -> bool:
        """The Library kept in ``home`` moved into ``game`` when it has none and the kept one
        was made by this editor for this project's Unity version; its files then dated now
        (``_touch``, addendum 2). One made by another is deleted (ADR-0161 addendum 10). Only the
        caches checked against what they were made from stay (``WARM_KEEP``): another change's
        import results led its scenes to a missing script (ADR-0161 addendum 13)."""
        kept, library = home / LIBRARY, game / LIBRARY
        if library.exists() or not kept.is_dir():
            return False
        try:
            stamp = json.loads((home / WARM_STAMP).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            stamp = None
        if stamp != _stamp(game, self._command[-1]):
            shutil.rmtree(_long(home), ignore_errors=True)
            return False
        if not _moved(kept, library):
            return False
        for item in Path(_long(library)).iterdir():
            if item.name not in WARM_KEEP:
                shutil.rmtree(item, ignore_errors=True) if item.is_dir() else item.unlink()
        _touch(game)
        return True

    def keep(self, home: Path, limit_bytes: int) -> bool:
        """The last good Library moved into ``home`` in place of the one there, with what made
        it, when it is no larger than ``limit_bytes`` (ADR-0161 addendum 10)."""
        library = self._library
        if library is None or not library.is_dir() or _size(library, limit_bytes) > limit_bytes:
            return False
        shutil.rmtree(_long(home), ignore_errors=True)
        home.mkdir(parents=True, exist_ok=True)
        if not _moved(library, home / LIBRARY):
            return False
        self._library = home / LIBRARY
        stamp = _stamp(library.parent, self._command[-1])
        (home / WARM_STAMP).write_text(json.dumps(stamp) + "\n", encoding="utf-8")
        return True

    def prime(self, game: Path, *, move: bool = False) -> None:
        """The last good import's Library put into ``game`` when it has none, its files then
        dated now (``_touch``); -runTests imports from there (ADR-0161 addendum 6), and compiles
        anew (``COMPILED`` is left behind, ADR-0161 addendum 14). ``move``:
        the Library's tree is done with, so it is moved, not copied; copied when the move
        fails, as when a Unity helper still holds a file (ADR-0161 addendum 8)."""
        library = game / LIBRARY
        if self._library is None or not self._library.is_dir() or library.exists():
            return
        if move and _moved(self._library, library):
            self._library = library  # the old place has none now
        else:
            shutil.copytree(_long(self._library), _long(library))
        for name in COMPILED:
            shutil.rmtree(_long(library / name), ignore_errors=True)
        _touch(game)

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
        results (a test failed), Unity's own code when it wrote none, 124 at the limit.
        -runTests imports and compiles the project first: when it wrote no results and its log
        says a C# error, CompileError (ADR-0161 addendum 6)."""
        log.parent.mkdir(parents=True, exist_ok=True)
        code, said, own, results = self._run_tests(game, log, timeout_s, "")
        marks: list[str] = []
        if _crashed_early(code, said, results):
            # once more, to logs of their own: the crashed Unity's handler may still hold the
            # first (ADR-0161 addendum 13); a run whose tests started is not run again (addendum 17)
            marks.append(RETRIED)
            code, said, own, results = self._run_tests(game, log, timeout_s, RETRY)
            if _crashed_early(code, said, results):
                marks.append(CRASHED)
        if CRASHED not in marks:
            _refused(said, own, ran=results.is_file())
        lines, answer = _answer(results, said)
        if answer is not None:  # it imported and ran: the next version starts from here
            self._library = game / LIBRARY
        elif code is not None and compile_failed(said):  # -runTests imports first: no run
            raise CompileError(t(Msg.UNITY_COMPILE_FAILED, log=str(own)))
        if code is None:
            answer = TIMED_OUT
        elif answer is None:
            answer = code if code != 0 else NO_RESULTS
        text = "\n".join([*lines, *marks])
        log.write_text(f"{text}\n{END} {answer}\n" if text else f"{END} {answer}\n",
                       encoding="utf-8")  # fmt: skip
        return answer

    def _run_tests(
        self, game: Path, log: Path, timeout_s: float, name: str
    ) -> tuple[int | None, str, Path, Path]:
        """One -runTests: Unity's code, what its log said, its log and its results file, each
        named after ``log`` with ``name`` (a second try's are its own)."""
        own, results = _beside(log, name + UNITY_LOG), _beside(log, name + RESULTS)
        results.unlink(missing_ok=True)
        clear_store(game, self._store_home, self._clear_prefs)  # nothing left from a run before
        command = [*self._command, "-batchmode", "-projectPath", str(game), "-runTests",
                   "-testPlatform", self._platform, "-testResults", str(results),
                   "-logFile", str(own)]  # fmt: skip
        if self._filter:
            command += ["-testFilter", self._filter]
        code = self._limited(command, own, timeout_s)
        return code, _said(own), own, results

    def _batch(self, game: Path, log: Path, timeout_s: float) -> int | None:
        command = [*self._command, "-batchmode", "-nographics", "-quit", "-accept-apiupdate",
                   "-projectPath", str(game), "-logFile", str(log)]  # fmt: skip
        code = self._limited(command, log, timeout_s)
        said = _said(log)
        _refused(said, log, ran=code == 0)
        if code != 0 and crashed(said):  # an import or check that crashed: said as a crash
            raise UnityCrashError(t(Msg.UNITY_CRASHED, log=str(log)))
        return code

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


def _stamp(game: Path, editor: str) -> dict[str, str]:
    """What a kept Library must match to be used: the editor that made it and the project's
    Unity version (ProjectSettings/ProjectVersion.txt)."""
    try:
        said = (game / VERSION_FILE).read_text(encoding="utf-8", errors="replace")
    except OSError:
        said = ""
    found = re.search(r"^m_EditorVersion:\s*(\S+)", said, re.MULTILINE)
    return {"editor": editor, "project": found.group(1) if found else ""}


def _size(folder: Path, limit: int) -> int:
    """The folder's bytes, counted up to just past ``limit``."""
    total = 0
    for root, _dirs, files in os.walk(_long(folder)):
        for name in files:
            try:
                total += (Path(root) / name).stat().st_size
            except OSError:
                continue
            if total > limit:
                return total
    return total


def _moved(source: Path, dest: Path) -> bool:
    """``source`` renamed to ``dest`` (one folder, the same disk): True, or False when Windows
    refused, ``source`` then left as it was."""
    try:
        Path(_long(source)).rename(_long(dest))
    except OSError:
        return False
    return True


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


SECOND_IMPORT = ".second.log"  # an import's try again after a crash: import.second.log
THIRD_IMPORT = ".third.log"  # and its last, on a Library made anew (ADR-0161 addendum 29)
RETRY = ".retry"  # a second try's logs: after-1.retry.unity.log, after-1.retry.results.xml
# The head of the Test Framework's line as the tests start: 1.9.0 (Unity 6) writes "Running tests
# for <settings>" just before it runs them, 1.1.33 (2022.3) "Running tests for EditMode" as it
# builds their settings (ADR-0161 addendum 17)
TESTS_STARTED = "Running tests for "
# Windows' codes for a process ended by an exception start 0xC000 (0xC0000005: access violation)
_EXCEPTION = 0xC0000000


def _crashed_early(code: int | None, said: str, results: Path) -> bool:
    """Unity ended natively before any test started (ADR-0161 addendum 17): no results, an
    exception's code or its crash handler's lines, and neither the Test Framework's start line
    nor a value in its log. Not one stopped at its limit, nor one whose tests had started."""
    if code is None or code == 0 or results.is_file():
        return False
    if (code & 0xFFFFFFFF) < _EXCEPTION and not crashed(said):
        return False
    return TESTS_STARTED not in said and not logged_values(said)


class UnityCrashError(VersionError):
    """Unity's native crash (its crash handler's lines in the log), not a missing licence."""


def _refused(said: str, log: Path, *, ran: bool) -> None:
    """VersionError when Unity did not run for want of a licence, or because another Editor has
    the project open. Only when it did not run (a test run wrote no results, an import did not
    end with 0): the licensing client can log a passing server error ("No ULF license found",
    Code 500) in a run that went on and wrote its results (ADR-0161 addendum 12)."""
    if ran:
        return
    if licence_missing(said) and not crashed(said):  # a crash is said as one, never as licence
        raise VersionError(t(Msg.UNITY_NO_LICENCE, log=str(log)))
    if project_open(said):
        raise VersionError(t(Msg.UNITY_PROJECT_OPEN, log=str(log)))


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
