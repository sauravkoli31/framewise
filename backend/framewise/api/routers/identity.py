"""Read-only aggregate for the identity review entry points."""

from fastapi import APIRouter
from sqlalchemy import func, select

from framewise.api.deps import get_engine
from framewise.contracts.envelope import ok
from framewise.contracts.enums import ClusterStatus
from framewise.db.models import Face, FaceCluster, Person, PersonReference
from framewise.db.session import make_session_factory
from framewise.faces.identity import confirmed_person_ids_subq

router = APIRouter()


@router.get("/identity/attention")
def identity_attention():
    """Summarize the identity work worth surfacing on Review and People.

    Suggestions stay a deferred import so API startup remains ML-free. The
    response is derived from existing identity tables; it creates no persistent
    task or queue state.
    """
    with make_session_factory(get_engine())() as session:
        from framewise.faces.suggest import cluster_suggestions

        clusters = session.scalars(
            select(FaceCluster)
            .where(FaceCluster.status == ClusterStatus.UNREVIEWED.value)
            .order_by(FaceCluster.id)
        ).all()
        suggestions = cluster_suggestions(session, [cluster.id for cluster in clusters])

        grouped: dict[int, dict] = {}
        confidence_rank = {"strong": 0, "likely": 1}
        for cluster in clusters:
            top = (suggestions.get(cluster.id) or [None])[0]
            if top is None or top.get("confidence") not in confidence_rank:
                continue
            person_id = int(top["person_id"])
            row = grouped.setdefault(person_id, {
                "group_count": 0,
                "top_confidence": top["confidence"],
                "top_score": float(top["score"]),
            })
            row["group_count"] += 1
            if (confidence_rank[top["confidence"]], -float(top["score"])) < (
                confidence_rank[row["top_confidence"]], -row["top_score"]
            ):
                row["top_confidence"] = top["confidence"]
                row["top_score"] = float(top["score"])

        confirmed_ids = set(session.scalars(confirmed_person_ids_subq()).all())
        people = {
            person.id: person
            for person in session.scalars(
                select(Person).where(Person.id.in_(confirmed_ids)).order_by(Person.id)
            )
        } if confirmed_ids else {}

        likely_people = [{
            "person_id": person_id,
            "name": people[person_id].name,
            "cover_crop_sha": people[person_id].cover_crop_sha,
            "group_count": details["group_count"],
            "top_confidence": details["top_confidence"],
        } for person_id, details in grouped.items() if person_id in people]
        likely_people.sort(key=lambda item: (
            -item["group_count"],
            confidence_rank[item["top_confidence"]],
            item["name"].casefold(),
            item["person_id"],
        ))

        ready_reference_ids = set(session.scalars(
            select(PersonReference.person_id).where(
                PersonReference.person_id.in_(confirmed_ids),
                PersonReference.status == "ready",
            )
        ).all()) if confirmed_ids else set()
        missing_ids = confirmed_ids - ready_reference_ids
        video_counts = dict(session.execute(
            select(Face.person_id, func.count(func.distinct(Face.video_id)))
            .where(Face.person_id.in_(missing_ids), Face.ignored == False)  # noqa: E712
            .group_by(Face.person_id)
        ).all()) if missing_ids else {}
        missing_references = [{
            "person_id": person_id,
            "name": people[person_id].name,
            "cover_crop_sha": people[person_id].cover_crop_sha,
            "video_count": video_counts.get(person_id, 0),
        } for person_id in missing_ids if person_id in people]
        missing_references.sort(key=lambda item: (
            -item["video_count"], item["name"].casefold(), item["person_id"]
        ))

        return ok({
            "summary": {
                "review_total": len(clusters),
                "confident_total": sum(item["group_count"] for item in likely_people),
                "people_missing_references": len(missing_references),
            },
            "likely_people": likely_people,
            "missing_references": missing_references,
        })
