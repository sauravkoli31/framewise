from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from framewise.db.models import Source


class SourceError(Exception):
    pass


def _validate_sub_path(sub_path: str, roots: list[Path]) -> Path:
    """A source must be an existing directory whose realpath is inside an
    allowlisted boot-time root. Returns the resolved (canonical) path or raises.

    ``sub_path`` may be **absolute** (resolved as-is) or **relative** — a plain
    name like ``"Family"`` or ``"Family/2024"`` is joined to each allowlisted
    root (so it means ``<root>/Family``). This matches the Settings UI, which
    asks for a folder *under the configured media roots*.

    This is the directory-registration counterpart to the file-serving
    chokepoint ``framewise.contracts.pathsafety.resolve_under_roots``. Both
    enforce the same boundary (realpath must be inside an allowlisted root), but
    differ deliberately: that helper rejects symlinks (TOCTOU defense for serving
    file *bytes*), whereas here we *resolve and store the canonical realpath*, so
    a symlinked source dir pointing inside an allowlisted root (a common NAS
    setup) is allowed and any later swap can't widen the boundary — we persist
    the resolved path, not the symlink. Escape via symlink/``..`` is impossible
    because the realpath (post-join) is what's checked against the roots."""
    if not roots:
        raise SourceError("no source roots configured")
    p = Path(sub_path)
    # absolute -> as-is; relative -> joined under each allowlisted root
    candidates = [p.resolve()] if p.is_absolute() else [(root / p).resolve() for root in roots]
    dirs = [c for c in candidates if c.is_dir()]
    if not dirs:
        raise SourceError("not a directory")
    for real in dirs:
        for root in roots:
            rroot = root.resolve()
            if real == rroot or rroot in real.parents:
                return real
    raise SourceError("path is outside the allowlisted source roots")


def add_source(session: Session, sub_path: str, label: str,
               roots: list[Path], type: str = "local") -> Source:
    real = _validate_sub_path(sub_path, roots)
    src = Source(label=label, root_path=str(real), type=type)
    session.add(src)
    session.flush()
    return src


def list_sources(session: Session) -> list[Source]:
    return list(session.scalars(select(Source).order_by(Source.id)))
