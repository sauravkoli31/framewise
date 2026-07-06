"""Streamed multipart upload with a hard byte cap — no full-body buffering.

The reference-image upload is security-sensitive: a malicious client could POST
a multi-gigabyte body to exhaust memory/disk. We never buffer the whole request.

  1. ``Content-Length`` is checked up front — a declared size already over the cap
     is rejected before reading a single byte.
  2. The raw request stream is consumed in bounded chunks, accumulating into a
     buffer and aborting the moment the running total exceeds the cap. At most
     ``cap + one chunk`` bytes are ever held in memory, so an over-cap upload is
     killed mid-stream rather than after buffering it whole.
  3. Only once the body is fully received *under* the cap do we hand it to
     Starlette's ``MultiPartParser`` to extract the ``file`` field.

NOTE on why we don't rely on ``MultiPartParser(max_part_size=...)``: that cap is
only enforced for non-file (plain) form fields. A part carrying a ``filename``
is streamed straight into a ``SpooledTemporaryFile`` and bypasses the check, so
it is NOT a usable size guard for file uploads. The streaming counter below is
the load-bearing mitigation.

ML-free: pure stdlib + Starlette. No image decode here — callers sniff magic
bytes themselves.
"""
from __future__ import annotations

from dataclasses import dataclass

from starlette.formparsers import MultiPartException, MultiPartParser
from starlette.requests import Request


class UploadTooLarge(Exception):
    """Raised when the upload exceeds the byte cap (maps to HTTP 413)."""


class UploadMalformed(Exception):
    """Raised when the multipart body is malformed or the field is missing."""


@dataclass
class UploadedFile:
    field_name: str
    filename: str | None
    content: bytes


async def _read_body_capped(request: Request, max_bytes: int) -> bytes:
    """Consume ``request.stream()`` in bounded chunks, aborting past ``max_bytes``.

    Never holds more than ``max_bytes`` + one stream chunk in memory.
    """
    total = 0
    chunks: list[bytes] = []
    async for chunk in request.stream():
        total += len(chunk)
        if total > max_bytes:
            raise UploadTooLarge()
        chunks.append(chunk)
    return b"".join(chunks)


async def read_capped_upload(request: Request, field: str, max_bytes: int) -> UploadedFile:
    """Read a single multipart file field, enforcing ``max_bytes`` while streaming.

    Raises:
        UploadTooLarge:  Content-Length over cap, or streamed body exceeds the cap.
        UploadMalformed: not multipart, malformed body, or ``field`` absent.
    """
    # Early reject: a declared body already larger than the cap never starts.
    cl = request.headers.get("content-length")
    if cl is not None:
        try:
            if int(cl) > max_bytes:
                raise UploadTooLarge()
        except ValueError:
            pass  # unparsable header — fall through to streamed enforcement

    # Stream the raw body under the cap, then parse the captured bytes. Replaying
    # the captured body as an async generator lets MultiPartParser consume it
    # without re-reading the (already-exhausted) request stream.
    body = await _read_body_capped(request, max_bytes)

    async def _replay():
        yield body

    parser = MultiPartParser(request.headers, _replay())
    try:
        form = await parser.parse()
    except MultiPartException:
        raise UploadMalformed() from None
    except KeyError:
        # No Content-Type header at all — starlette's parser looks it up with
        # a bare dict access, so a body-less POST would otherwise 500.
        raise UploadMalformed() from None

    try:
        upload = form[field]
    except KeyError:
        await form.close()
        raise UploadMalformed() from None

    # Starlette returns a str for plain form fields and an UploadFile for files.
    if not hasattr(upload, "read"):
        await form.close()
        raise UploadMalformed() from None

    content = await upload.read()
    filename = getattr(upload, "filename", None)
    await form.close()
    return UploadedFile(field_name=field, filename=filename, content=content)
