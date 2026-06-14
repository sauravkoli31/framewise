from pathlib import Path

from lfw import parse_pairs, image_path


def test_parse_pairs_one_fold():
    text = "1\t1\nAlice\t1\t2\nAlice\t1\tBob\t3\n"
    pairs, folds = parse_pairs(text)
    assert pairs == [("Alice", 1, "Alice", 2, 1),
                     ("Alice", 1, "Bob", 3, 0)]
    assert folds == [0, 0]


def test_parse_pairs_two_folds_counts():
    rows = ["2\t1"]
    for fold in range(2):
        rows.append(f"P{fold}\t1\t2")           # matched
        rows.append(f"A{fold}\t1\tB{fold}\t2")  # mismatched
    pairs, folds = parse_pairs("\n".join(rows))
    assert len(pairs) == 4
    assert folds == [0, 0, 1, 1]
    assert [p[4] for p in pairs] == [1, 0, 1, 0]


def test_image_path_zero_pads():
    p = image_path("/data/lfw", "Abel_Pacheco", 4)
    assert p == Path("/data/lfw/lfw-deepfunneled/Abel_Pacheco/Abel_Pacheco_0004.jpg")
