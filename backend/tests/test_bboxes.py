import math

import pytest

from framewise.contracts.bboxes import bbox_vector


def test_bbox_vector_accepts_four_finite_ordered_values():
    assert bbox_vector([1, 2.5, 10, 20]) == [1.0, 2.5, 10.0, 20.0]
    assert bbox_vector(None, nullable=True) is None


@pytest.mark.parametrize(
    "bad",
    [
        [1, 2, 3],
        [1, 2, 1, 4],
        [1, 4, 3, 4],
        [1, 2, math.nan, 4],
        [1, 2, math.inf, 4],
        None,
    ],
)
def test_bbox_vector_rejects_invalid_values(bad):
    with pytest.raises(ValueError):
        bbox_vector(bad)
