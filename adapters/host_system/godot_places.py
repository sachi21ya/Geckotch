"""Where ``nightplay setup`` looks for Godot on Windows (ADR-0091).

Every place comes from the environment (no fixed drive: the dist's leak check refuses one).
The PATH first, then the usual places a person puts or installs Godot. Shallow globs only,
so that looking takes well under a second.
"""

from __future__ import annotations

import shutil
from collections.abc import Mapping
from pathlib import Path

NAMES = ("Godot*.exe", "godot*.exe")
PATH_NAMES = ("godot", "godot4", "Godot")


def _places(environ: Mapping[str, str]) -> list[tuple[Path, tuple[str, ...]]]:
    """(folder, the globs below it) for each usual place that the environment names."""
    home = environ.get("USERPROFILE", "")
    local = environ.get("LOCALAPPDATA", "")
    programs = [environ.get(name, "") for name in ("ProgramFiles", "ProgramFiles(x86)")]
    places: list[tuple[Path, tuple[str, ...]]] = []
    if home:
        downloads = Path(home) / "Downloads"
        places += [(downloads, ("Godot*.exe", "Godot*/Godot*.exe", "Godot*/*/Godot*.exe")),
                   (Path(home) / "Desktop", ("Godot*.exe", "Godot*/Godot*.exe")),
                   (Path(home) / "scoop" / "apps", ("godot*/current/*.exe",))]  # fmt: skip
    if local:
        places += [(Path(local) / "Programs", ("Godot*/Godot*.exe", "Godot*/*/Godot*.exe")),
                   (Path(local) / "Microsoft" / "WinGet" / "Packages",
                    ("GodotEngine*/Godot*.exe", "GodotEngine*/*/Godot*.exe"))]  # fmt: skip
    for root in filter(None, programs):
        places += [(Path(root), ("Godot*/Godot*.exe", "Godot*/*/Godot*.exe")),
                   (Path(root) / "Steam" / "steamapps" / "common" / "Godot Engine",
                    ("*.exe",))]  # fmt: skip
    return places


class SystemGodotPlaces:
    def candidates(self, environ: Mapping[str, str]) -> list[str]:
        """Every Godot found, the PATH's first, each once."""
        found: list[str] = []
        for name in PATH_NAMES:
            hit = shutil.which(name, path=environ.get("PATH", ""))
            if hit:
                found.append(str(Path(hit)))
        for folder, globs in _places(environ):
            if not folder.is_dir():
                continue
            for pattern in globs:
                found += [str(p) for p in sorted(folder.glob(pattern)) if p.is_file()]
        return list(dict.fromkeys(found))
