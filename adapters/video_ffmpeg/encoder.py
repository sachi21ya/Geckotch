"""Join PNG screenshots into an H.264 MP4 with ffmpeg, a slideshow of the steps (Q5)."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from collections.abc import Sequence
from pathlib import Path

from core.ports import VideoUnavailableError

_TIMEOUT_S = 120


class FfmpegVideoEncoder:
    def __init__(self, executable: str = "ffmpeg") -> None:
        self._executable = executable

    def encode(self, frames: Sequence[bytes], seconds_per_frame: float) -> bytes:
        if not frames:
            raise ValueError("a video needs at least one frame")
        if seconds_per_frame <= 0:
            raise ValueError("seconds_per_frame must be positive")
        ffmpeg = shutil.which(self._executable)
        if ffmpeg is None:
            raise VideoUnavailableError(f"{self._executable} is not installed")
        with tempfile.TemporaryDirectory(prefix="nightplay-video-") as folder:
            directory = Path(folder)
            for index, frame in enumerate(frames):
                (directory / f"frame-{index:05d}.png").write_bytes(frame)
            output = directory / "video.mp4"
            command = [
                ffmpeg,
                "-loglevel", "error",
                "-y",
                "-framerate", f"1/{seconds_per_frame:g}",
                "-i", str(directory / "frame-%05d.png"),
                "-c:v", "libx264",
                "-r", "30",
                "-pix_fmt", "yuv420p",
                # H.264 needs even dimensions.
                "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2",
                "-movflags", "+faststart",
                str(output),
            ]  # fmt: skip
            try:
                completed = subprocess.run(
                    command, capture_output=True, check=False, timeout=_TIMEOUT_S
                )
            except (OSError, subprocess.TimeoutExpired) as error:
                raise VideoUnavailableError(f"ffmpeg could not run: {error}") from error
            if completed.returncode != 0 or not output.is_file():
                detail = completed.stderr.decode("utf-8", "replace").strip()[-500:]
                raise VideoUnavailableError(f"ffmpeg failed: {detail}")
            return output.read_bytes()
