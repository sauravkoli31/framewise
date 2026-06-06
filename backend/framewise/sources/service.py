from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from framewise.db.models import Source


class SourceError(Exception):
    pass


def _validate_sub_path(sub_path: str, roots: list[Path]) -> Path:
    """A source must be an existing directory whose realpath is inside an
    allowlisted boot-time root. Returns the resolved path or raises."""
    if not roots:
        raise SourceError("no source roots configured")
    real = Path(sub_path).resolve()
    if not real.is_dir():
        raise SourceError("not a directory")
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
