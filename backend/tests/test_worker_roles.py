from framewise.contracts.enums import JobType
from framewise.worker.roles import filters_for_role


def test_all_role_is_unrestricted():
    assert filters_for_role("all") == (None, None)


def test_general_role_excludes_detection():
    include_types, exclude_types = filters_for_role("general")
    assert include_types is None
    assert exclude_types == {JobType.DETECT_FACES}


def test_detect_role_includes_only_detection():
    include_types, exclude_types = filters_for_role("detect")
    assert include_types == {JobType.DETECT_FACES}
    assert exclude_types is None
