"""Where the ``nightplay ui`` feedback is kept: the game's nightplay\\feedback\\ (ADR-0092).

One JSON per check (``<stamp>.json``), and the zip the person sends: every check with feedback,
exported without the values, and a README.txt that says what is in it.
"""

from __future__ import annotations

import json
import zipfile
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from apps.ui.results import load_check
from core.i18n import Msg, t
from core.ui.checks import CheckReadError
from core.ui.feedback import Feedback, FeedbackError, exported, read_feedback

README = "README.txt"


class FeedbackStore:
    def __init__(
        self, folder: Path, results: Path, *, now: Callable[[], datetime] = datetime.now
    ) -> None:
        self.folder = folder
        self._results = results
        self._now = now

    def load(self, stamp: str) -> Feedback | None:
        file = self.folder / f"{stamp}.json"
        if not file.is_file():
            return None
        try:
            return read_feedback(file.read_text(encoding="utf-8"))
        except (OSError, FeedbackError):
            return None

    def save(self, feedback: Feedback) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / f"{feedback.stamp}.json").write_text(feedback.to_text(), encoding="utf-8")

    def given(self) -> list[Feedback]:
        if not self.folder.is_dir():
            return []
        found = (self.load(f.stem) for f in sorted(self.folder.glob("*.json")))
        return [feedback for feedback in found if feedback is not None]

    def contents(self) -> dict[str, str]:
        """Every file the zip would hold, by name; {} when there is no feedback yet. The page
        shows exactly this before anything is written (PM 11/26)."""
        files: dict[str, str] = {}
        for feedback in self.given():
            result = self._results / f"{feedback.stamp}.json"
            try:
                check = load_check(result)
            except (OSError, CheckReadError):
                continue
            text = json.dumps(exported(check, feedback), ensure_ascii=False, indent=2)
            files[f"{feedback.stamp}.json"] = text + "\n"
        if not files:
            return {}
        return {README: t(Msg.UI_FEEDBACK_README) + "\n", **files}

    def export(self) -> Path | None:
        """One zip of ``contents()``; None when there is no feedback yet."""
        files = self.contents()
        if not files:
            return None
        out = self.folder / f"geckotch-feedback-{self._now():%Y%m%d-%H%M%S}.zip"
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zipped:
            for name, text in files.items():
                zipped.writestr(name, text)
        return out
