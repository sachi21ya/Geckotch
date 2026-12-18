"""Ports: the only way core talks to the outside world (ADR-0001, ADR-0008).

Every port is a synchronous Protocol (ADR-0002). Adapters implement them without
inheriting from anything; the shared contract tests in tests/contracts decide whether
an adapter behaves correctly.

Coordinates are device pixels with the origin at the top-left of the screen. Failures
of the test environment are raised as RunEnvironmentError so that results can be
classified as 環境 (spec 6.3).
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from contextlib import AbstractContextManager
from datetime import datetime
from pathlib import Path
from typing import Protocol

from core.bisect.chain import ChainSource
from core.model import (
    Advanced,
    AppState,
    ArtifactRef,
    CommandInfo,
    FileChange,
    FrameInput,
    GameLaunch,
    GameTestsRun,
    JsonValue,
    LaunchOptions,
    LLMRequest,
    LLMResponse,
    LogEntry,
    Point,
    ProbeInfo,
    Screenshot,
    Size,
    TextFile,
    TicketDraft,
    TicketRef,
    UiNode,
    Workspace,
)
from core.observe.sweep import SweepPart

# --- Errors -----------------------------------------------------------------------------


class PortError(Exception):
    """Base of the failures a port reports."""


class RunEnvironmentError(PortError):
    """The test environment failed rather than the game: classified as 環境 (spec 6.3)."""


class DeviceUnavailableError(RunEnvironmentError):
    """The device or emulator stopped, disconnected, or could not install the app."""


class ProbeUnavailableError(RunEnvironmentError):
    """The probe inside the game cannot be reached."""


class GameStoppedError(PortError):
    """A frame-stepped game stopped answering, or its process ended (ADR-0016).

    Not an environment failure: a game that hangs or exits mid-run is what the stall
    and crash watchers look for.
    """

    def __init__(self, message: str, *, exited: bool, exit_code: int | None = None) -> None:
        super().__init__(message)
        self.exited = exited
        self.exit_code = exit_code


class ProbeCommandError(PortError):
    """A debug command is unknown to the game or failed while running."""


class LLMUnavailableError(PortError):
    """No LLM can be called: none is configured, or the budget is used up."""


class TrackerError(PortError):
    """The ticket tracker refused or failed a request."""


class ArtifactNotFoundError(PortError):
    """No artifact is stored under the requested key."""


class VideoUnavailableError(PortError):
    """No video can be made, for example because ffmpeg is not installed."""


class WorkspaceError(PortError):
    """A checked-out copy could not be made: an unknown ref, or git failed."""


# --- Ports ------------------------------------------------------------------------------


class MeasureLockPort(Protocol):
    """This PC's measuring lock, on a PC shared with NightPlay's measuring (rc7): the page's
    recording and check hold it while they run Godot, waiting their turn for it."""

    def hold(
        self, owner: str, *, waiting: Callable[[str], None], minutes: int | None = None
    ) -> AbstractContextManager[None]:
        """Wait for the lock (``waiting`` is told whom for, each time it looks), hold it
        inside the ``with``, give it back after. ``minutes``: how long it will hold it, said on
        the ticket as lock-take.sh's tickets say it (None: a long ticket, rc12)."""
        ...


class ClockPort(Protocol):
    def monotonic(self) -> float:
        """Seconds from an arbitrary origin. Never goes back."""
        ...

    def now(self) -> datetime:
        """Current wall-clock time, timezone-aware."""
        ...

    def sleep(self, seconds: float) -> None:
        """Block for ``seconds``. Only condition waits may call this (ADR-0002).

        Raises ValueError for a negative duration.
        """
        ...


class DoctorPort(Protocol):
    """What ``nightplay doctor`` looks at on this PC (ADR-0102)."""

    def run(self, command: Sequence[str]) -> tuple[int, str]:
        """Run a short command (a version, git rev-parse): its exit code and what it printed
        (both streams); (-1, why) when it cannot be started."""
        ...

    def free_bytes(self, folder: Path) -> int:
        """The room on the disk ``folder`` is on (or would be on, made later)."""
        ...

    def can_listen(self) -> bool:
        """Whether a port on 127.0.0.1 can be opened (and is closed again) for the page."""
        ...


class ProcessHostPort(Protocol):
    """The operating system as the host of the processes NightPlay starts."""

    def unthrottled(self) -> AbstractContextManager[None]:
        """While entered, the processes this one starts are not slowed down by the system.

        Some systems run a process with no window in front on slower cores. Where there
        is nothing of the kind, this does nothing. Only processes started by this one
        are touched, and no setting of the system.
        """
        ...


class BackgroundPort(Protocol):
    """Processes that go on after the call that started them has returned (ADR-0065)."""

    def start(self, command: Sequence[str], *, log: Path, cwd: Path) -> int:
        """Start the command with its output (both streams) going to log; return its pid.

        No window opens for it. Raises OSError when it cannot be started.
        """
        ...

    def alive(self, pid: int) -> bool:
        """Is the process still running? False for a pid that is not a process."""
        ...


class DevicePort(Protocol):
    """A device or emulator running the game, driven like a player would (spec 4.1)."""

    def launch_app(self, options: LaunchOptions) -> None:
        """Start the app from a fresh process, closing any running instance first."""
        ...

    def close_app(self) -> None: ...

    def app_state(self) -> AppState: ...

    def screen_size(self) -> Size: ...

    def tap(self, point: Point) -> None: ...

    def input_text(self, text: str) -> None:
        """Type into the element that has focus."""
        ...

    def swipe(self, start: Point, end: Point) -> None: ...

    def back(self) -> None:
        """Press the platform's back button (browser back on the web)."""
        ...

    def screenshot(self) -> Screenshot: ...

    def read_logs(self) -> list[LogEntry]:
        """Return the log entries seen since the previous call, oldest first."""
        ...


class ProbePort(Protocol):
    """The NightPlay SDK inside the game (spec 4.1, probe protocol v1 in T1-1)."""

    def hello(self) -> ProbeInfo: ...

    def ui_tree(self) -> UiNode: ...

    def hit_test(self, point: Point) -> tuple[str, ...]:
        """Return node ids from the root down to the topmost node at ``point``.

        Empty when no node with bounds contains the point. Used to notice that a popup
        covers the element about to be tapped (B4).
        """
        ...

    def read_state(self, paths: Sequence[str]) -> dict[str, JsonValue]:
        """Return the values of the existing paths. Missing paths are left out."""
        ...

    def list_commands(self) -> list[CommandInfo]: ...

    def run_command(self, name: str, args: Mapping[str, JsonValue]) -> JsonValue:
        """Run a registered debug command. Raises ProbeCommandError."""
        ...

    def freeze_time(self, at: datetime) -> None: ...

    def seed_rng(self, seed: int) -> None: ...


class SteppedGamePort(Protocol):
    """A game that advances only when told, with the NightPlay addon inside (ADR-0014).

    Every call after launch may raise GameStoppedError when the game hangs or exits.
    """

    def launch(self, launch: GameLaunch) -> ProbeInfo:
        """Start a fresh process, connect and say hello. Raises RunEnvironmentError."""
        ...

    def close(self) -> None:
        """Ask the game to quit and make sure the process is gone."""
        ...

    def advance(self, frames: int, inputs: Sequence[FrameInput]) -> Advanced:
        """Queue ``inputs`` (absolute frames), then let ``frames`` frames run."""
        ...

    def scene(self) -> str: ...

    def load_scene(self, scene: str) -> None:
        """Have the game's own loader change to ``scene`` (ADR-0014, ``scene.load``).
        Raises ProbeCommandError when the game has no loader or does not know the name."""
        ...

    def read_state(self, paths: Sequence[str]) -> dict[str, JsonValue]:
        """Return the values of the existing paths. Missing paths are left out."""
        ...

    def run_command(self, name: str, args: Mapping[str, JsonValue]) -> JsonValue:
        """Run a command the game registered. Raises ProbeCommandError."""
        ...

    def read_logs(self) -> list[LogEntry]:
        """Return the warnings and errors printed since the previous call, oldest first."""
        ...

    def state_paths(self) -> list[str]:
        """Every state path the game can answer, sorted."""
        ...

    def save_state(self, path: str) -> str:
        """Write a checkpoint of the game as it is now to ``path`` (ADR-0017). Returns
        the scene. Raises ProbeCommandError when the game cannot save."""
        ...

    def load_state(self, path: str) -> str:
        """Put the game back as the checkpoint at ``path`` had it. Returns the scene.
        Raises ProbeCommandError when the file or the game refuses."""
        ...

    def release(self) -> None:
        """Stop holding frames and let a person play on; close() then leaves it running."""
        ...


class GameTestsPort(Protocol):
    """The game's own test suite, run with the twin observer inside (ADR-0022)."""

    def available(self, game_dir: Path) -> bool:
        """Whether the game at ``game_dir`` has tests this port can run."""
        ...

    def run(
        self,
        game_dir: Path,
        out_dir: Path,
        *,
        seed: int,
        scripts: Collection[str] | None = None,
    ) -> GameTestsRun:
        """Run every test once; the evidence and the traces go under ``out_dir``.

        ``scripts``: only the test scripts with these file names (None: all of them).
        Failing tests are not an error. Raises RunEnvironmentError when nothing ran."""
        ...


class AiTestsPort(Protocol):
    """Tests an AI agent wrote into the game's nightplay/ai_tests/, run once (ADR-0066)."""

    def run(self, game_dir: Path, log: Path, *, timeout_s: float) -> None:
        """Run ``res://nightplay/ai_tests/run.gd`` headless; everything it prints goes to ``log``,
        then a last line ``NP_EXIT <code>`` (124 when it was stopped at ``timeout_s``).

        user:// is a folder of the run, never the player's. Raises RunEnvironmentError
        when Godot cannot be started."""
        ...


class SweepPort(Protocol):
    """The scene sweep's Godot (ADR-0095): the given scenes opened one by one."""

    def run(self, game_dir: Path, scenes: Sequence[str], log: Path, *, frames: int) -> SweepPart:
        """Open ``scenes`` in order in one Godot, each run ``frames`` frames; what it printed
        (also kept in ``log``) and how it ended. A Godot that hung is stopped (exit None).
        Raises RunEnvironmentError when Godot cannot be started."""
        ...


class ChainPort(Protocol):
    """A chain of one-commit changes on a base, in a clone of NightPlay's own (ADR-0067)."""

    def build(self, base: str, sources: Sequence[ChainSource], branch: str) -> tuple[str, ...]:
        """Put each source's commit on ``base`` in order, one commit each named after it.

        Returns the commits from the base to the tip (``len(sources) + 1``). The sources'
        repositories get no branch. Raises WorkspaceError when a change does not apply."""
        ...


class LLMPort(Protocol):
    """Provisional; revised in T2-1."""

    def complete(self, request: LLMRequest) -> LLMResponse:
        """Raises LLMUnavailableError when no LLM can be called."""
        ...


class WorkspacePort(Protocol):
    """Checked-out copies of the game's repository, one folder per name (G7, ADR-0020)."""

    def prepare(self, name: str, ref: str) -> Workspace:
        """Check ``ref`` out, detached, in the folder ``name``; reuse the folder if it exists.

        Raises WorkspaceError when the ref is unknown or the copy cannot be made.
        """
        ...


class ChangesPort(Protocol):
    """What differs between two versions of the game's repository (ADR-0025)."""

    def changes(self, base: str, ref: str) -> tuple[FileChange, ...]:
        """Every file that differs between the two refs, with both of its versions.

        Raises WorkspaceError when a ref is unknown.
        """
        ...


class TrackerPort(Protocol):
    """Provisional; revised in T3-3."""

    def create_ticket(self, draft: TicketDraft) -> TicketRef: ...


class DefinitionStorePort(Protocol):
    """Where test definitions live: nightplay.yaml, interrupts and tests (ADR-0006)."""

    def project_file(self) -> TextFile | None: ...

    def interrupt_files(self) -> list[TextFile]:
        """Return the interrupt definitions, in name order."""
        ...

    def test_files(self) -> list[TextFile]:
        """Return the test definitions, in name order."""
        ...


class ArtifactStorePort(Protocol):
    """Screenshots, videos, logs and other evidence kept on the customer's machine."""

    def put(self, key: str, data: bytes, media_type: str) -> ArtifactRef:
        """Store ``data`` under ``key``, replacing anything stored there before."""
        ...

    def get(self, ref: ArtifactRef) -> bytes:
        """Raises ArtifactNotFoundError."""
        ...


class VideoEncoderPort(Protocol):
    """Turns screenshots into a video for bug reports (spec 4.1 Recorder, Q5 of T0-7)."""

    def encode(self, frames: Sequence[bytes], seconds_per_frame: float) -> bytes:
        """Join PNG ``frames`` into an MP4 (H.264) video. Raises VideoUnavailableError."""
        ...
