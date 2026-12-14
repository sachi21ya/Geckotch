"""ArtifactStorePort on the local file system."""

from __future__ import annotations

from pathlib import Path

from core.model import ArtifactRef
from core.ports import ArtifactNotFoundError


class FsArtifactStore:
    """Stores each artifact at ``root/<key>``; keys are relative paths with "/" separators."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def put(self, key: str, data: bytes, media_type: str) -> ArtifactRef:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return ArtifactRef(key, media_type)

    def get(self, ref: ArtifactRef) -> bytes:
        path = self._path(ref.key)
        if not path.is_file():
            raise ArtifactNotFoundError(ref.key)
        return path.read_bytes()

    def path_of(self, ref: ArtifactRef) -> Path:
        """Where the artifact lives, for the HTML report to link to (T0-8)."""
        return self._path(ref.key)

    def _path(self, key: str) -> Path:
        parts = key.split("/")
        if not key or "\\" in key or ":" in key or any(part in ("", ".", "..") for part in parts):
            raise ValueError(f"invalid artifact key: {key!r}")
        return self.root.joinpath(*parts)
