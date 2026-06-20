"""On-disk handling for uploaded reference images.

The API (Stage 6) streams the raw upload to a *pending* temp file at
``data_dir/pending_refs/{reference_id}`` and enqueues an EMBED_REFERENCE job;
the worker handler reads that file, embeds, writes content-addressed artifacts,
and deletes the temp on success. The reaper cleans up abandoned pending files.

This module is ML-free (no cv2/insightface): it only does path math + bytes I/O,
so it stays importable on the API path.
"""
from __future__ import annotations

from pathlib import Path

PENDING_DIR = "pending_refs"


def pending_dir(data_dir: Path) -> Path:
    return Path(data_dir) / PENDING_DIR


def pending_path(data_dir: Path, reference_id: int) -> Path:
    """Temp location for a reference upload, keyed by its DB row id.

    The id is an int, so there is no path-traversal surface; it is stringified
    directly.
    """
    return pending_dir(data_dir) / str(int(reference_id))


def write_pending(data_dir: Path, reference_id: int, raw: bytes) -> Path:
    """Write the raw upload bytes to the pending temp path (creating the dir).
    Returns the path. Used by the API on upload."""
    dest = pending_path(data_dir, reference_id)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(raw)
    return dest


def read_pending(data_dir: Path, reference_id: int) -> bytes | None:
    """Read the pending temp bytes, or None if the file is gone."""
    p = pending_path(data_dir, reference_id)
    try:
        return p.read_bytes()
    except FileNotFoundError:
        return None


def delete_pending(data_dir: Path, reference_id: int) -> None:
    """Remove the pending temp file if present (idempotent)."""
    pending_path(data_dir, reference_id).unlink(missing_ok=True)
