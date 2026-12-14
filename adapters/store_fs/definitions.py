"""Test definitions from a project folder (ADR-0006, ADR-0010).

    <project>/nightplay.yaml          optional
    <project>/interrupts/**/*.yaml    the interrupt dictionary
    <project>/tests/**/*.yaml         the tests

".yml" works too. Files are read as UTF-8, with or without a byte order mark.
"""

from __future__ import annotations

from pathlib import Path

from core.model import TextFile

PROJECT_FILE = "nightplay.yaml"
_SUFFIXES = (".yaml", ".yml")


class FsDefinitionStore:
    def __init__(self, root: Path) -> None:
        self.root = root

    def project_file(self) -> TextFile | None:
        path = self.root / PROJECT_FILE
        return self._read(path) if path.is_file() else None

    def interrupt_files(self) -> list[TextFile]:
        return self._read_all("interrupts")

    def test_files(self) -> list[TextFile]:
        return self._read_all("tests")

    def _read_all(self, folder: str) -> list[TextFile]:
        base = self.root / folder
        if not base.is_dir():
            return []
        paths = [path for path in base.rglob("*") if path.is_file() and path.suffix in _SUFFIXES]
        return sorted((self._read(path) for path in paths), key=lambda file: file.name)

    def _read(self, path: Path) -> TextFile:
        name = path.relative_to(self.root).as_posix()
        return TextFile(name, path.read_text(encoding="utf-8-sig"))
