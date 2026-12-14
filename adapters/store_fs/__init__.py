"""Artifacts as files under a run folder on the customer's machine (B9, spec 8)."""

from adapters.store_fs.artifacts import FsArtifactStore
from adapters.store_fs.definitions import FsDefinitionStore

__all__ = ["FsArtifactStore", "FsDefinitionStore"]
