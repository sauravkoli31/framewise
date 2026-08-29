import base64
from typing import Any, Generic, TypeVar
from pydantic import BaseModel

T = TypeVar("T")


def ok(data: Any) -> dict:
    return {"ok": True, "data": data}


def error(code: str, message: str) -> dict:
    return {"ok": False, "error": {"code": code, "message": message}}


def encode_cursor(offset: int) -> str:
    return base64.urlsafe_b64encode(str(offset).encode()).decode()


_INT64_MAX = 2**63 - 1  # OFFSET binds are signed 64-bit on legacy database and Postgres


def decode_cursor(cursor: str | None) -> int | None:
    """Decode an offset cursor. Values encode_cursor could never have produced
    (negative, or past the signed-64 bind range) decode to None so callers'
    invalid-cursor fallback (offset 0) applies instead of a DB error/overflow."""
    if cursor is None:
        return None
    offset = int(base64.urlsafe_b64decode(cursor.encode()).decode())
    if offset < 0 or offset > _INT64_MAX:
        return None
    return offset


def safe_decode_cursor(cursor: str | None) -> int:
    """Decode a pagination cursor, returning 0 on any invalid input."""
    if cursor is None:
        return 0
    try:
        result = decode_cursor(cursor)
        return result if result is not None else 0
    except Exception:
        return 0


class Page(BaseModel, Generic[T]):
    items: list[T]
    next_cursor: str | None = None
