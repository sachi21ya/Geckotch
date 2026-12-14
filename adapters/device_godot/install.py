"""Copy the addon into a Godot project and keep it out of exports (ADR-0014).

``nightplay godot install`` touches no setting of project.godot: the probe comes in
through the addon's boot scene, named on the command line. The only setting it edits
is the exclude filter of every export preset. Edits are idempotent. Files Godot
generates next to the addon (*.uid, *.import) are kept, so that reinstalling does not
churn the game's history.
"""

from __future__ import annotations

import re
import shutil
from dataclasses import dataclass
from pathlib import Path

ADDON_SOURCE = Path(__file__).resolve().parents[2] / "godot_addon" / "addons" / "nightplay"
ADDON_FOLDER = Path("addons") / "nightplay"
EXCLUDE = "addons/nightplay/*"
_KEEP_SUFFIXES = (".uid", ".import")
_EXCLUDE_LINE = re.compile(r'^exclude_filter="(?P<value>.*)"\s*$')


@dataclass(frozen=True)
class InstallReport:
    copied: tuple[str, ...]
    changes: tuple[str, ...]  # English, one line per edited setting


def install_addon(game_dir: Path, source: Path = ADDON_SOURCE) -> InstallReport:
    if not (game_dir / "project.godot").is_file():
        raise FileNotFoundError(f"no project.godot in {game_dir}")
    copied = _copy(source, game_dir / ADDON_FOLDER)
    changes: list[str] = []
    presets = game_dir / "export_presets.cfg"
    if presets.is_file():
        new_text, count = exclude_from_export(presets.read_text(encoding="utf-8"))
        if count:
            presets.write_text(new_text, encoding="utf-8", newline="\n")
            changes.append(f"export_presets.cfg: exclude {EXCLUDE} in {count} preset(s)")
    return InstallReport(tuple(copied), tuple(changes))


def addon_differences(game_dir: Path, source: Path = ADDON_SOURCE) -> tuple[str, ...]:
    """The addon files this NightPlay carries that the game lacks or has in another version.

    Compared by content, so no version number has to be kept up to date by hand; line
    endings do not count (git on Windows may check text out with CRLF). Files only the
    game has (Godot's *.uid and *.import, or a file an older addon had) are not asked
    about: the addon's boot scene does not load them.
    """
    target = game_dir / ADDON_FOLDER
    differing = []
    for path in sorted(source.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(source)
        installed = target / relative
        if not installed.is_file() or _text(installed) != _text(path):
            differing.append(relative.as_posix())
    return tuple(differing)


def sync_addon(game_dir: Path, source: Path = ADDON_SOURCE) -> tuple[str, ...]:
    """Make the game's addon this NightPlay's, touching nothing else (ADR-0026).

    For a checkout the eval or twin run owns: unlike ``install_addon`` it leaves the
    export presets alone. Returns the files that were missing or different.
    """
    differing = addon_differences(game_dir, source)
    if differing:
        _copy(source, game_dir / ADDON_FOLDER)
    return differing


def _text(path: Path) -> bytes:
    return path.read_bytes().replace(b"\r\n", b"\n")


def exclude_from_export(text: str) -> tuple[str, int]:
    lines = text.split("\n")
    count = 0
    for index, line in enumerate(lines):
        match = _EXCLUDE_LINE.match(line)
        if match is None:
            continue
        parts = [part.strip() for part in match["value"].split(",") if part.strip()]
        if EXCLUDE in parts:
            continue
        lines[index] = f'exclude_filter="{", ".join([*parts, EXCLUDE])}"'
        count += 1
    return "\n".join(lines), count


def _copy(source: Path, target: Path) -> list[str]:
    if not source.is_dir():
        raise FileNotFoundError(f"addon source not found: {source}")
    target.mkdir(parents=True, exist_ok=True)
    wanted = {path.relative_to(source) for path in source.rglob("*") if path.is_file()}
    for existing in sorted(target.rglob("*")):
        relative = existing.relative_to(target)
        if not existing.is_file() or relative in wanted:
            continue
        if existing.suffix in _KEEP_SUFFIXES and relative.with_suffix("") in wanted:
            continue  # Godot's .uid / .import of a file the addon still has
        existing.unlink()
    copied = []
    for relative in sorted(wanted):
        destination = target / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / relative, destination)
        copied.append(relative.as_posix())
    return copied
