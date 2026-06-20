"""Helpers for distinguishing user-confirmed people from provisional ones.

Clustering (`recluster`) creates a provisional `Person` per group so that
cross-video unification (`assign_online` + `auto_merge_persons`) has something
to attach faces to. Those provisional persons are internal plumbing — they must
NOT surface as named people in the UI. A person becomes user-confirmed when the
user names/merges/bulk-assigns it (its faces become LOCKED — see
`faces/review.py`), OR when the user creates the person from a reference photo
alone (which attaches a ready `PersonReference` but may lock zero faces). So a
person is confirmed if they have >=1 locked non-ignored face OR >=1 attached,
ready reference; every user-facing people listing filters on this signal.
"""
from sqlalchemy import select

from framewise.db.models import Face, PersonReference


def confirmed_person_ids_subq():
    """A scalar subquery of person ids the user has confirmed — i.e. persons with
    at least one locked, non-ignored face, OR at least one attached
    (``person_id`` set) ready ``PersonReference``. Provisional persons
    auto-created by `recluster` have neither and are excluded. The reference leg
    is what lets a reference-only person (created from a photo with no selected
    clusters, hence zero locked faces) still count as confirmed."""
    locked_faces = (
        select(Face.person_id)
        .where(Face.locked == True,  # noqa: E712
               Face.person_id.is_not(None),
               Face.ignored == False)  # noqa: E712
    )
    ready_refs = (
        select(PersonReference.person_id)
        .where(PersonReference.person_id.is_not(None),
               PersonReference.status == "ready")
    )
    # UNION (not UNION ALL) dedupes; the compound select works both as a scalar
    # `.in_(...)` operand and with `session.scalars(...)`.
    return locked_faces.union(ready_refs)
