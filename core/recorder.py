"""Keep the evidence of one attempt: screenshots, UI trees, logs, result and video.

The Recorder follows a run as its ExecutionObserver (spec 4.1, 6.1-5). Everything goes
through the ArtifactStorePort, under ``prefix`` (for example
``2026-10-15T0300/shop-buy-potion/attempt-1``). Evidence that cannot be taken, such as a
screenshot after a crash, is noted and skipped: recording never stops a run.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from core.model import ArtifactRef, ExecutionResult, StepResult
from core.ports import ArtifactStorePort, DevicePort, PortError, ProbePort, VideoEncoderPort
from core.records import dumps
from core.schema import Step, TestDefinition
from core.verifier import Verdict

PNG = "image/png"
JSON = "application/json"
MP4 = "video/mp4"


@dataclass(frozen=True)
class StepEvidence:
    step_id: str
    before: ArtifactRef | None
    after: ArtifactRef | None
    ui_tree: ArtifactRef | None


@dataclass(frozen=True)
class AttemptRecord:
    prefix: str
    steps: tuple[StepEvidence, ...]
    logs: ArtifactRef | None
    result: ArtifactRef | None
    video: ArtifactRef | None
    problems: tuple[str, ...] = field(default=())  # English notes on evidence not taken


class Recorder:
    def __init__(
        self,
        device: DevicePort,
        probe: ProbePort,
        artifacts: ArtifactStorePort,
        prefix: str,
        *,
        video: VideoEncoderPort | None = None,
        seconds_per_frame: float = 1.0,
    ) -> None:
        self._device = device
        self._probe = probe
        self._artifacts = artifacts
        self._prefix = prefix.rstrip("/")
        self._video = video
        self._seconds_per_frame = seconds_per_frame
        self._steps: list[StepEvidence] = []
        self._frames: list[bytes] = []
        self._problems: list[str] = []
        self._index = 0
        self._before: ArtifactRef | None = None
        self._logs: ArtifactRef | None = None

    # --- ExecutionObserver ------------------------------------------------------------

    def run_started(self, test: TestDefinition) -> None:
        self._steps, self._frames, self._problems = [], [], []
        self._index, self._before, self._logs = 0, None, None

    def step_started(self, step: Step) -> None:
        self._index += 1
        self._before = self._screenshot(f"{self._step_name(step.id)}-before.png")

    def step_finished(self, result: StepResult) -> None:
        name = self._step_name(result.step_id)
        after = self._screenshot(f"{name}-after.png")
        tree = self._ui_tree(f"{name}-ui.json")
        self._steps.append(StepEvidence(result.step_id, self._before, after, tree))

    def run_finished(self, result: ExecutionResult) -> None:
        self._logs = self._put("logs.json", dumps(result.logs), JSON)

    # --- after the verdict ------------------------------------------------------------

    def finish(
        self, test: TestDefinition, result: ExecutionResult, verdict: Verdict
    ) -> AttemptRecord:
        """Store the result with its verdict, and a video when the attempt failed (Q5)."""
        video = None
        if not verdict.passed and self._video is not None and self._frames:
            try:
                encoded = self._video.encode(self._frames, self._seconds_per_frame)
                video = self._put("video.mp4", encoded, MP4)
            except PortError as error:
                self._problems.append(f"video: {error}")
        steps = tuple(self._steps)
        document = {
            "test_id": test.id,
            "title": test.title,
            "result": result,
            "verdict": verdict,
            "evidence": steps,
            "problems": list(self._problems),
        }
        stored = self._put("result.json", dumps(document), JSON)
        return AttemptRecord(self._prefix, steps, self._logs, stored, video, tuple(self._problems))

    # --- helpers ----------------------------------------------------------------------

    def _step_name(self, step_id: str) -> str:
        return f"{self._index:02d}-{step_id}"

    def _screenshot(self, name: str) -> ArtifactRef | None:
        try:
            shot = self._device.screenshot()
        except PortError as error:
            self._problems.append(f"{name}: {error}")
            return None
        self._frames.append(shot.png)
        return self._put(name, shot.png, PNG)

    def _ui_tree(self, name: str) -> ArtifactRef | None:
        try:
            tree = self._probe.ui_tree()
        except PortError as error:
            self._problems.append(f"{name}: {error}")
            return None
        return self._put(name, dumps(tree), JSON)

    def _put(self, name: str, data: bytes, media_type: str) -> ArtifactRef | None:
        try:
            return self._artifacts.put(f"{self._prefix}/{name}", data, media_type)
        except PortError as error:
            self._problems.append(f"{name}: {error}")
            return None
