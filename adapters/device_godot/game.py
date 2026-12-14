"""SteppedGamePort for a Godot game with the NightPlay addon (ADR-0014)."""

from __future__ import annotations

import contextlib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, ValidationError

from adapters.device_godot.install import addon_differences
from adapters.device_godot.launcher import GodotProcess, free_port
from adapters.device_godot.messages import (
    AdvanceResult,
    LoadedResult,
    PathsResult,
    SavedResult,
    SceneResult,
    TargetsResult,
)
from adapters.device_godot.transport_tcp import ResponseTimeoutError, TcpTransport
from adapters.probe_protocol.client import ProtocolProbe
from core.explore.menu import Target
from core.i18n import Msg, t
from core.model import (
    Advanced,
    FrameInput,
    GameEvent,
    GameEventKind,
    GameLaunch,
    JsonValue,
    LogEntry,
    ProbeInfo,
)
from core.ports import (
    ClockPort,
    DeviceUnavailableError,
    GameStoppedError,
    ProbeCommandError,
    ProbeUnavailableError,
)

BOOT_SCENE = "res://addons/nightplay/boot.tscn"
COMMAND_METHOD = "command.run"  # the protocol method behind run_command
_QUIT_GRACE_S = 10.0
_EXIT_GRACE_S = 5.0  # a closed connection: give the process time to finish exiting


class AddonMismatchError(DeviceUnavailableError):
    """The game's addon is not the one this NightPlay carries (ADR-0026); Japanese message."""


@dataclass(frozen=True)
class GodotConfig:
    executable: Path
    project: Path  # the folder of project.godot
    glue: Path  # the folder with states.gd and rules.gd
    log_dir: Path
    fixed_fps: int = 60
    response_timeout_s: float = 15.0
    command_timeout_s: float = 60.0  # game commands (command.run) may do a lot at once
    connect_timeout_s: float = 60.0
    stall_s: float = 30.0
    dark_below: float = 0.04
    flat_below: float = 0.015
    # user:// of the game (ADR-0018). None: log_dir/appdata; drawn runs use
    # render_user_dir when given, so the shader cache survives between them.
    user_dir: Path | None = None
    render_user_dir: Path | None = None
    # More "--key=value" arguments for the game's side (after "--"), e.g. the twin
    # observer's (ADR-0022).
    extra_args: tuple[str, ...] = ()
    # "stopped" or "live": does the audio clock run while NightPlay runs the game (ADR-0023).
    audio: str = "stopped"
    # While a scene of the project loads on a thread, the next frame waits for it, so the
    # load lands on the frame after the request in every run (ADR-0048).
    hold_loads: bool = True
    # A hidden desktop to start the game on (ADR-0087): a drawn game that takes neither the
    # person's screen nor their cursor. "": the person's own desktop.
    hidden_desktop: str = ""


def command_line(config: GodotConfig, launch: GameLaunch, port: int) -> list[str]:
    args = [
        str(config.executable),
        "--fixed-fps",
        str(config.fixed_fps),
        "--path",
        str(config.project),
    ]
    if not launch.render:
        args.append("--headless")
    # The engine's own log goes with the run's evidence, not to user://logs, where
    # another run would rotate it.
    args += ["--log-file", str(config.log_dir / "godot_file.log")]
    args.append(BOOT_SCENE)  # the probe comes in through this scene, not an autoload
    args += [
        "--",
        f"--np-port={port}",
        f"--np-seed={launch.seed}",
        f"--np-glue={config.glue.as_posix()}",
        f"--np-run={launch.run_id}",
        f"--np-stall={config.stall_s:g}",
        f"--np-dark={config.dark_below:g}",
        f"--np-flat={config.flat_below:g}",
        f"--np-audio={config.audio}",
        f"--np-hold-loads={int(config.hold_loads)}",
    ]
    args += [f"--{key}={value}" for key, value in launch.parameters.items()]
    args += config.extra_args
    return args


class GodotGame:
    def __init__(self, config: GodotConfig, clock: ClockPort) -> None:
        self._config = config
        self._clock = clock
        self._process: GodotProcess | None = None
        self._transport: TcpTransport | None = None
        self._probe: ProtocolProbe | None = None
        self._released = False

    @property
    def process(self) -> GodotProcess | None:
        return self._process

    def launch(self, launch: GameLaunch) -> ProbeInfo:
        self.close()
        if not self._config.executable.is_file():
            raise DeviceUnavailableError(f"Godot not found: {self._config.executable}")
        differing = addon_differences(self._config.project)
        if differing:
            # Another version of the addon would run with flags it does not read.
            raise AddonMismatchError(
                t(
                    Msg.GODOT_ADDON_STALE,
                    path=str(self._config.project),
                    files=", ".join(differing),
                )
            )
        port = free_port()
        log_dir = self._config.log_dir
        user_dir = self._config.user_dir or log_dir / "appdata"
        if launch.render and self._config.render_user_dir is not None:
            user_dir = self._config.render_user_dir
        self._process = GodotProcess(
            command_line(self._config, launch, port),
            log_dir,
            self._clock,
            user_dir=user_dir,
            desktop=self._config.hidden_desktop,
        )
        process = self._process
        self._transport = TcpTransport(
            port,
            self._clock,
            response_timeout_s=self._config.response_timeout_s,
            method_timeouts={COMMAND_METHOD: self._config.command_timeout_s},
        )
        try:
            self._transport.connect(self._config.connect_timeout_s, still_starting=process.running)
        except ProbeUnavailableError as error:
            process.stop(0.0)
            code = process.exit_code
            self._process = None
            raise DeviceUnavailableError(
                f"the game did not open its port (exit code {code}): {error}"
            ) from None
        self._probe = ProtocolProbe(self._transport)
        return self._guard(self._probe.hello)

    def close(self) -> None:
        if self._released:
            # A person plays on: leave the process running, only hang up.
            if self._transport is not None:
                self._transport.close()
            self._transport, self._probe, self._process = None, None, None
            self._released = False
            return
        if self._transport is not None:
            with contextlib.suppress(ProbeUnavailableError):
                self._transport("run.quit", {})
            self._transport.close()
        if self._process is not None:
            self._process.stop(_QUIT_GRACE_S)
        self._transport = None
        self._probe = None

    def advance(self, frames: int, inputs: Sequence[FrameInput]) -> Advanced:
        if inputs:
            events: list[JsonValue] = [
                {"frame": i.frame, "action": i.action, "pressed": i.pressed, "strength": i.strength}
                for i in inputs
            ]
            self._call("input.sequence", {"events": events}, None)
        result = self._call("run.advance", {"frames": frames}, AdvanceResult)
        assert isinstance(result, AdvanceResult)
        kinds = {kind.value for kind in GameEventKind}
        events_seen = tuple(
            GameEvent(GameEventKind(event.kind), event.frame, event.scene, dict(event.data))
            for event in result.events
            if event.kind in kinds  # a newer addon may report more; this runner ignores them
        )
        return Advanced(result.frame, result.scene, events_seen)

    def scene(self) -> str:
        result = self._call("scene.current", {}, SceneResult)
        assert isinstance(result, SceneResult)
        return result.scene

    def ui_targets(self) -> list[Target]:
        """The buttons that can be pressed now (geckotch walk, PM 11/27)."""
        result = self._call("ui.targets", {}, TargetsResult)
        assert isinstance(result, TargetsResult)
        return [Target(t.name, t.text, float(t.x), float(t.y)) for t in result.targets]

    def press(self, action: str, pressed: bool = True) -> None:
        """One input now (``click:<name>`` presses a button, an action is held until let go
        with ``pressed=False``), recorded like any other."""
        self._call("input.action", {"action": action, "pressed": pressed}, None)

    def load_scene(self, scene: str) -> None:
        self._call("scene.load", {"scene": scene}, None)

    def read_state(self, paths: Sequence[str]) -> dict[str, JsonValue]:
        probe = self._require_probe()
        return self._guard(lambda: probe.read_state(paths))

    def run_command(self, name: str, args: Mapping[str, JsonValue]) -> JsonValue:
        probe = self._require_probe()
        return self._guard(lambda: probe.run_command(name, args))

    def state_paths(self) -> list[str]:
        result = self._call("state.paths", {}, PathsResult)
        assert isinstance(result, PathsResult)
        return sorted(result.paths)

    def save_state(self, path: str) -> str:
        result = self._call("state.save", {"path": path}, SavedResult)
        assert isinstance(result, SavedResult)
        return result.scene

    def load_state(self, path: str) -> str:
        result = self._call("state.load", {"path": path}, LoadedResult)
        assert isinstance(result, LoadedResult)
        return result.scene

    def release(self) -> None:
        self._call("run.release", {}, None)
        self._released = True

    # --- Geckotch tapes (ADR-0064) ------------------------------------------------------

    def tape_record(
        self,
        path: str,
        paths: Sequence[str],
        every: int,
        frames: int,
        inputs: Sequence[FrameInput],
        stepped: bool = False,
    ) -> None:
        """Start recording to ``path``; the frames run on the wall clock from now on, or,
        ``stepped``, only as ``advance`` gives them (as a replay does; geckotch walk)."""
        if inputs:
            events: list[JsonValue] = [
                {"frame": i.frame, "action": i.action, "pressed": i.pressed, "strength": i.strength}
                for i in inputs
            ]
            self._call("input.sequence", {"events": events}, None)
        params: dict[str, JsonValue] = {
            "path": path,
            "paths": list(paths),
            "every": every,
            "frames": frames,
        }
        if stepped:
            params["stepped"] = True
        self._call("tape.record", params, None)

    def wait_exit(self, limit_s: float) -> bool:
        """Wait until the game ends by itself (the person closed it); False after ``limit_s``."""
        process = self._process
        return process is None or process.wait_exit(limit_s)

    def tape_play(
        self, path: str, out: str, paths: Sequence[str], every: int, telemetry: str = ""
    ) -> None:
        params: dict[str, JsonValue] = {
            "path": path,
            "out": out,
            "paths": list(paths),
            "every": every,
        }
        if telemetry:  # every frame's work, nodes, state and inputs (ADR-0099)
            params["telemetry"] = telemetry
        self._call("tape.play", params, None)

    def tape_finish(self) -> None:
        self._call("tape.finish", {}, None)

    def read_logs(self) -> list[LogEntry]:
        if self._process is None:
            return []
        return self._process.logs.read(final=not self._process.running())

    # --- helpers ------------------------------------------------------------------

    def _require_probe(self) -> ProtocolProbe:
        if self._probe is None:
            raise DeviceUnavailableError("the game is not running")
        return self._probe

    def _call(
        self, method: str, params: Mapping[str, JsonValue], model: type[BaseModel] | None
    ) -> BaseModel | None:
        transport = self._transport
        if transport is None:
            raise DeviceUnavailableError("the game is not running")

        def send() -> BaseModel | None:
            raw = transport(method, params)
            if not isinstance(raw, dict):
                raise ProbeUnavailableError(f"{method}: malformed response")
            if raw.get("error") is not None:
                error = raw["error"]
                text = f"{method}: {error}"
                if isinstance(error, dict) and error.get("code") in (1001, 1002, -32602):
                    raise ProbeCommandError(text)
                raise ProbeUnavailableError(text)
            if model is None:
                return None
            try:
                return model.model_validate(raw.get("result"))
            except ValidationError as error:
                raise ProbeUnavailableError(f"{method}: malformed result: {error}") from None

        return self._guard(send)

    def _guard[T](self, call: Callable[[], T]) -> T:
        try:
            return call()
        except ResponseTimeoutError as error:
            if self._process is not None and not self._process.running():
                raise self._exited() from None
            raise GameStoppedError(str(error), exited=False) from None
        except ProbeUnavailableError as error:
            if self._process is not None and self._process.wait_exit(_EXIT_GRACE_S):
                raise self._exited() from None
            raise GameStoppedError(str(error), exited=False) from None

    def _exited(self) -> GameStoppedError:
        code = self._process.exit_code if self._process is not None else None
        return GameStoppedError(f"the game exited (code {code})", exited=True, exit_code=code)
