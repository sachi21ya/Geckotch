"""Does Godot read a script without a parse error? (ADR-0056)

`godot --check-only --script res://<file>` loads one script of the project. Its exit code
is not used: it does not register the game's autoloads, so a valid script that names one
fails with "Compile Error: Identifier not found". A script the parser cannot read prints
"Parse Error"; that is what is looked for. One file per process.
"""

from __future__ import annotations

import subprocess
import tempfile
from collections.abc import Mapping
from pathlib import Path

from adapters.device_godot.launcher import godot_environment

CHECK_TIMEOUT_S = 120.0
PARSE_ERROR = b"Parse Error"


def script_parses(
    executable: Path, project: Path, res_path: str, environ: Mapping[str, str] | None = None
) -> bool:
    """True when the parser reads the script at ``res_path`` of the project at ``project``."""
    with tempfile.TemporaryDirectory(prefix="np-check-") as user_dir:
        try:
            done = subprocess.run(
                [
                    str(executable),
                    "--headless",
                    "--path",
                    str(project),
                    "--check-only",
                    "--script",
                    res_path,
                ],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=CHECK_TIMEOUT_S,
                check=False,
                env=godot_environment(Path(user_dir), environ),
            )
        except (subprocess.TimeoutExpired, OSError):  # no answer: the file is not used
            return False
    return PARSE_ERROR not in done.stdout + done.stderr
