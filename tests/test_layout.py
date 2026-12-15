"""Arrange, make the same size, align, spread evenly; free rotation and flip upside down."""
import pytest

from refpad.core import layout
from refpad.core.store import BoardItem, normalize_angle


def _items():
    out = []
    for i, (w, h) in enumerate(((400, 300), (200, 500), (300, 300))):
        it = BoardItem(f"p{i}.jpg", w, h, cx=i * 700.0, cy=i * 90.0)
        out.append(it)
    return out


def test_align_left_and_bottom():
    items = _items()
    layout.align(items, "left")
    assert len({round(it.bounds().left(), 3) for it in items}) == 1
    layout.align(items, "bottom")
    assert len({round(it.bounds().bottom(), 3) for it in items}) == 1


def test_same_height_and_width():
    items = _items()
    layout.same_size(items, "height")
    assert len({round(it.eh, 3) for it in items}) == 1
    layout.same_size(items, "width")
    assert len({round(it.ew, 3) for it in items}) == 1


def test_spread_evenly():
    items = _items()
    layout.align(items, "top")
    layout.distribute(items, "x")
    bs = sorted((it.bounds() for it in items), key=lambda b: b.left())
    gaps = [round(bs[i + 1].left() - bs[i].right(), 3) for i in range(len(bs) - 1)]
    assert gaps[0] == gaps[1]


@pytest.mark.parametrize("how", ["rows", "packed", "name", "random"])
def test_arrange_has_no_overlaps(how):
    items = _items() * 1
    layout.arrange(items, 900, how)
    bs = [it.bounds() for it in items]
    for i in range(len(bs)):
        for j in range(i + 1, len(bs)):
            assert not bs[i].intersects(bs[j])


def test_free_angle_bounds_and_json():
    it = BoardItem("a.jpg", 400, 200)
    w0 = it.bounds().width()
    it.angle = 45
    assert it.bounds().width() > w0 and it.frame().width() == w0
    back = BoardItem.from_json(it.to_json())
    assert back.angle == 45
    assert normalize_angle(270) == -90 and normalize_angle(-190) == 170
