from framewise.contracts.enums import (
    VideoStatus, JobType, JobStatus, ClusterStatus, CardStatus,
    ConstraintType, QualityFlag,
)


def test_status_values_are_stable():
    assert VideoStatus.READY.value == "ready"
    assert VideoStatus.FAILED.value == "failed"
    assert set(JobStatus) >= {JobStatus.QUEUED, JobStatus.RUNNING,
                              JobStatus.DONE, JobStatus.FAILED}


def test_card_status_maps_from_video_status():
    assert CardStatus.from_video(VideoStatus.PROBING) == CardStatus.PROBING
    assert CardStatus.from_video(VideoStatus.DETECTING) == CardStatus.DETECTING_FACES
    assert CardStatus.from_video(VideoStatus.READY) == CardStatus.READY


def test_quality_flags_are_bitwise():
    f = QualityFlag.LOW_DET | QualityFlag.BLURRY
    assert f & QualityFlag.LOW_DET
    assert not (f & QualityFlag.SMALL)


def test_constraint_types():
    assert ConstraintType.MUST.value == "MUST"
    assert ConstraintType.CANNOT.value == "CANNOT"


def test_cluster_status_has_needs_review():
    assert ClusterStatus.NEEDS_REVIEW.value == "needs_review"


def test_cluster_status_values_are_stable():
    # Locks the contract: FaceCluster.status read/write sites across the
    # codebase compare/assign ClusterStatus.<MEMBER>.value rather than bare
    # string literals (issue #19). If one of these values ever changes, every
    # call site changes with it instead of silently drifting out of sync.
    assert ClusterStatus.UNREVIEWED.value == "unreviewed"
    assert ClusterStatus.NAMED.value == "named"
    assert ClusterStatus.IGNORED.value == "ignored"
    assert ClusterStatus.NEEDS_REVIEW.value == "needs_review"
