from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import select, func, distinct, union_all, case, or_, String

from framewise.api.deps import get_engine
from framewise.contracts.envelope import ok, error, encode_cursor, decode_cursor
from framewise.contracts.enums import CardStatus, VideoStatus
from framewise.db.models import Video, Face, Person, WatchHistory
from framewise.db.session import make_session_factory
from framewise.discovery.rows import same_folder, with_same_people
from framewise.faces.identity import confirmed_person_ids_subq

router = APIRouter()
PAGE = 60
_INT64_MAX = 2**63 - 1   # SQLite INTEGER is signed 64-bit; binding a larger int raises OverflowError
_SORTS = {"newest", "oldest", "longest", "recent_watch", "largest"}


def _parse_csv(raw: str) -> list[str]:
    """Parse a comma-separated string into stripped, lower-cased, deduped tokens."""
    out: list[str] = []
    for tok in raw.split(","):
        tok = tok.strip().lower()
        if tok:
            out.append(tok)
    return list(dict.fromkeys(out))


def _clamp_size(raw: int | None) -> int | None:
    """Clamp a size bound (bytes) into the SQLite signed-64 range; None passes through.
    Negatives become 0 so an absurd lower bound can't accidentally exclude everything."""
    if raw is None:
        return None
    if raw < 0:
        return 0
    if raw > _INT64_MAX:
        return _INT64_MAX
    return raw


def _parse_ids(raw: str) -> list[int]:
    """Parse a comma-separated id list into clamped, deduped ints. Drops blanks,
    non-numeric tokens, and out-of-(signed-64)-range values so they can never
    reach the SQLite bind layer (which would 500). Order-preserving + deduped."""
    out: list[int] = []
    for tok in raw.split(","):
        tok = tok.strip()
        if not tok:
            continue
        try:
            n = int(tok)
        except ValueError:
            continue
        if -_INT64_MAX - 1 <= n <= _INT64_MAX:
            out.append(n)
    return list(dict.fromkeys(out))


def _safe_decode_cursor(cursor: str | None) -> int:
    """Decode a pagination cursor, returning 0 on any invalid input."""
    if cursor is None:
        return 0
    try:
        result = decode_cursor(cursor)
        return result if result is not None else 0
    except Exception:
        return 0


@router.get("/videos",
            responses={200: {"description": "Videos, optionally filtered/searched/sorted"},
                       422: {"description": "Request validation error"}})
def list_videos(people: str | None = None, match: str = "AND",
                ids: str | None = None, cursor: str | None = None,
                q: str | None = None, clusters: str | None = None,
                filetype: str | None = None,
                size_min: int | None = None, size_max: int | None = None,
                sort: str = "newest", include_people: bool = False,
                page: int | None = None):
    # `page` (1-indexed) drives the numbered Library pager; `cursor` (an encoded
    # offset) is the legacy infinite-scroll path. `page` wins when provided.
    off = (page - 1) * PAGE if (page is not None and page >= 1) else _safe_decode_cursor(cursor)
    # Clamp: an absurd `page` would otherwise overflow the signed-64 OFFSET bind
    # (OverflowError → 500); a clamped offset just yields an empty page. The
    # cursor path is already guarded ≥ 0 by decode_cursor, but clamp anyway.
    off = min(max(off, 0), _INT64_MAX)
    is_and = match.upper() == "AND"
    sort = sort if sort in _SORTS else "newest"
    with make_session_factory(get_engine())() as s:
        stmt = select(Video).where(Video.deleted == False)  # noqa: E712
        if ids is not None:
            # batch fetch by id (e.g. a detail page's same_folder/similar lists) —
            # an explicit empty/all-invalid set correctly yields no rows.
            stmt = stmt.where(Video.id.in_(_parse_ids(ids)))

        # --- union match across people + clusters selectors ---------------------
        pids = _parse_ids(people) if people else []
        cids = _parse_ids(clusters) if clusters else []
        n_selectors = len(pids) + len(cids)
        if n_selectors:
            # Each (video_id, selector_key) row marks one selector a video satisfies.
            # selector_key is namespaced ("p:<id>" / "c:<id>") so a person id and a
            # cluster id with the same numeric value never collide.
            legs = []
            if pids:
                legs.append(
                    select(Face.video_id.label("vid"),
                           ("p:" + func.cast(Face.person_id, String)).label("sel"))
                    .where(Face.person_id.in_(pids), Face.ignored == False)  # noqa: E712
                    .distinct())
            if cids:
                legs.append(
                    select(Face.video_id.label("vid"),
                           ("c:" + func.cast(Face.cluster_id, String)).label("sel"))
                    .where(Face.cluster_id.in_(cids), Face.ignored == False)  # noqa: E712
                    .distinct())
            matched = union_all(*legs).subquery()
            sub = select(matched.c.vid).group_by(matched.c.vid)
            if is_and:
                # AND ⇒ every selected selector matched (count distinct == n).
                sub = sub.having(func.count(distinct(matched.c.sel)) == n_selectors)
            stmt = stmt.where(Video.id.in_(sub))

        # --- q: filename OR associated non-ignored person name ------------------
        rank = None
        if q and q.strip():
            ql = q.strip().lower()
            like = f"%{ql}%"
            prefix = f"{ql}%"
            # Match only CONFIRMED people by name — provisional "Person N" rows
            # auto-created by clustering must not surface in search.
            name_match = (select(Face.video_id)
                          .join(Person, Person.id == Face.person_id)
                          .where(Face.ignored == False,  # noqa: E712
                                 Person.id.in_(confirmed_person_ids_subq()),
                                 func.lower(Person.name).like(like)))
            stmt = stmt.where(or_(func.lower(Video.filename).like(like),
                                  Video.id.in_(name_match)))
            # Rank: exact filename (0) < prefix filename (1) < other substring (2).
            rank = case(
                (func.lower(Video.filename) == ql, 0),
                (func.lower(Video.filename).like(prefix), 1),
                else_=2,
            )

        # --- filetype: match the real filename extension, or the requested type
        #     as a token in ffprobe's comma-joined container list (e.g.
        #     "mov,mp4,m4a,3gp,3g2,mj2") — container is rarely a bare "mp4". -----
        if filetype:
            exts = [e.lower() for e in _parse_csv(filetype)]
            if exts:
                conds = []
                for ext in exts:
                    conds.append(func.lower(Video.filename).like(f"%.{ext}"))
                    c = func.lower(func.coalesce(Video.container, ""))
                    conds.append(c == ext)
                    conds.append(c.like(f"{ext},%"))
                    conds.append(c.like(f"%,{ext}"))
                    conds.append(c.like(f"%,{ext},%"))
                stmt = stmt.where(or_(*conds))

        # --- size bounds (bytes, inclusive) ------------------------------------
        smin, smax = _clamp_size(size_min), _clamp_size(size_max)
        if smin is not None:
            stmt = stmt.where(Video.size >= smin)
        if smax is not None:
            stmt = stmt.where(Video.size <= smax)

        # --- total (count the filtered set before sort/join/paging) -----------
        # Counted here so the numbered pager knows how many pages exist. The
        # recent_watch outerjoin below could fan out rows, so count first.
        total = s.scalar(select(func.count()).select_from(stmt.subquery())) or 0
        pages = max(1, (total + PAGE - 1) // PAGE)

        # --- sort (always end with Video.id for stable offset pagination) ------
        if sort == "recent_watch":
            stmt = stmt.outerjoin(WatchHistory, WatchHistory.video_id == Video.id)

        order = list(_order_by(sort))
        if rank is not None:
            order = [rank.asc()] + order
        stmt = stmt.order_by(*order)

        rows = s.scalars(stmt.offset(off).limit(PAGE + 1)).all()
        items = [_card(v) for v in rows[:PAGE]]
        if include_people:
            pmap = _people_for_videos(s, [v.id for v in rows[:PAGE]])
            for it in items:
                it["people"] = pmap.get(it["id"], [])
        nxt = encode_cursor(off + PAGE) if len(rows) > PAGE else None
    return ok({"items": items, "next_cursor": nxt,
               "total": total, "page": off // PAGE + 1, "pages": pages})


def _order_by(sort: str):
    """Order-by clauses for a sort, with Video.id appended as a stable tiebreaker.
    fs_created uses NULLS-LAST emulation (a flag column first) so unset dates and
    unwatched videos always sink to the bottom regardless of asc/desc direction."""
    if sort == "oldest":
        return (Video.fs_created.is_(None).asc(), Video.fs_created.asc(), Video.id.asc())
    if sort == "longest":
        return (Video.duration.is_(None).asc(), Video.duration.desc(), Video.id.desc())
    if sort == "recent_watch":
        return (WatchHistory.watched_at.is_(None).asc(),
                WatchHistory.watched_at.desc(), Video.id.desc())
    if sort == "largest":
        return (Video.size.is_(None).asc(), Video.size.desc(), Video.id.desc())
    # newest (default)
    return (Video.fs_created.is_(None).asc(), Video.fs_created.desc(), Video.id.desc())


def _card(v: Video) -> dict:
    playable = bool(v.playable)
    try:
        vs = VideoStatus(v.status)
        cs = CardStatus.from_video(vs)
        if vs == VideoStatus.READY and not playable:
            cs = CardStatus.PREVIEW_ONLY
        status = cs.value
    except ValueError:
        status = CardStatus.PROBING.value
    return {"id": v.id, "filename": v.filename, "thumb_sha": v.thumbnail_sha,
            "status": status, "playable": playable, "duration": v.duration,
            "size": v.size,
            "fs_created": v.fs_created.isoformat() if v.fs_created else None}


# Also imported by library.py (continue endpoint) — keep importable without ML deps.
def _people_for_videos(s, vids: list[int], cap: int = 3) -> dict[int, list[dict]]:
    """Top-`cap` confirmed, non-ignored people per video (by face count), as
    {video_id: [{id, name, cover_sha}]}. One grouped query — never N+1."""
    if not vids:
        return {}
    cnt = func.count(Face.id).label("c")
    rows = s.execute(
        select(Face.video_id, Person.id, Person.name, Person.cover_face_id, cnt)
        .join(Person, Person.id == Face.person_id)
        .where(Face.video_id.in_(vids), Face.ignored == False,  # noqa: E712
               Person.id.in_(confirmed_person_ids_subq()))
        .group_by(Face.video_id, Person.id)
        .order_by(Face.video_id, cnt.desc(), Person.id)).all()
    cover_ids = [r[3] for r in rows if r[3] is not None]
    crops: dict[int, str] = {}
    if cover_ids:
        crops = {fid: sha for fid, sha in s.execute(
            select(Face.id, Face.crop_sha).where(Face.id.in_(cover_ids))).all()}
    out: dict[int, list[dict]] = {}
    for vid, pid, name, cover, _c in rows:
        lst = out.setdefault(vid, [])
        if len(lst) >= cap:
            continue
        lst.append({"id": pid, "name": name,
                    "cover_sha": (crops.get(cover) if cover is not None else None)})
    return out


@router.get("/videos/{video_id}", responses={404: {"description": "Video not found"}})
def video_detail(video_id: int):
    with make_session_factory(get_engine())() as s:
        try:
            v = s.get(Video, video_id)
        except (OverflowError, ValueError):
            v = None
        if v is None or v.deleted:
            return JSONResponse(error("not_found", "video not found"), status_code=404)
        people = s.execute(
            select(Person.id, Person.name, Person.cover_face_id)
            .join(Face, Face.person_id == Person.id)
            .where(Face.video_id == video_id, Face.ignored == False,  # noqa: E712
                   Person.id.in_(confirmed_person_ids_subq()))
            .group_by(Person.id)).all()
        cover_ids = [cover for _, _, cover in people if cover is not None]
        crops: dict[int, str] = {}
        if cover_ids:
            crops = {fid: sha for fid, sha in s.execute(
                select(Face.id, Face.crop_sha).where(Face.id.in_(cover_ids))).all()}
        wh = s.scalar(select(WatchHistory).where(WatchHistory.video_id == video_id))
        playable = bool(v.playable)
        data = {
            "id": v.id, "filename": v.filename, "duration": v.duration,
            "width": v.width, "height": v.height, "fps": v.fps,
            "container": v.container, "video_codec": v.video_codec, "audio_codec": v.audio_codec,
            "size": v.size, "thumb_sha": v.thumbnail_sha, "playable": playable,
            "status": v.status,
            "people": [{"id": pid, "name": name, "cover_face_id": cover,
                        "cover_crop_sha": (crops.get(cover) if cover is not None else None)}
                       for pid, name, cover in people],
            "same_folder": [x.id for x in same_folder(s, video_id)],
            "similar": [x.id for x in with_same_people(s, video_id)],
            "watch_position_s": (wh.position_s if wh else None),
        }
    return ok(data)
