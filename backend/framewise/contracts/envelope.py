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


def decode_cursor(cursor: str | None) -> int | None:
    if cursor is None:
        return None
    return int(base64.urlsafe_b64decode(cursor.encode()).decode())


class Page(BaseModel, Generic[T]):
    items: list[T]
    next_cursor: str | None = None
