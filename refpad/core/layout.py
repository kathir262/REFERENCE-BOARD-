"""Laying pictures out on the board: arrange, make the same size, align and spread evenly.

Works on BoardItem objects in place (the caller records the change for undo). Every function uses the box
each item takes on the board (bounds()), so turned pictures line up by what you see.
"""
import math
import os
import random

GAP = 24.0


def _name(it) -> str:
    return os.path.basename(it.src or it.image or it.note).lower()


def arrange(items, row_width: float, how: str = "rows"):
    """Tidy rows starting where the first item is. how: rows (current order), packed (tallest first, so
    rows waste little space), name (by file name) or random."""
    if not items:
        return
    order = list(items)
    if how == "packed":
        order.sort(key=lambda it: it.bounds().height(), reverse=True)
    elif how == "name":
        order.sort(key=_name)
    elif how == "random":
        random.shuffle(order)
    b0 = min(it.bounds().left() for it in items), min(it.bounds().top() for it in items)
    limit = max(max(it.bounds().width() for it in order), row_width)
    x = y = row_h = 0.0
    for it in order:
        b = it.bounds()
        if x > 0 and x + b.width() > limit:
            x, y, row_h = 0.0, y + row_h + GAP, 0.0
        it.move_to(b0[0] + x, b0[1] + y)
        x += b.width() + GAP
        row_h = max(row_h, b.height())


def row_width_for(items, aspect: float) -> float:
    area = sum(it.bounds().width() * it.bounds().height() for it in items)
    return math.sqrt(max(1.0, area) * max(0.3, aspect)) * 1.15


def same_size(items, how: str = "height"):
    """Makes the items the same height, width or size (area), at their average; each keeps its centre."""
    items = [it for it in items if not it.is_note and not it.locked]
    if len(items) < 2:
        return
    if how == "height":
        vals = [it.eh for it in items]
    elif how == "width":
        vals = [it.ew for it in items]
    else:
        vals = [math.sqrt(it.ew * it.eh) for it in items]
    target = sum(vals) / len(vals)
    for it, v in zip(items, vals):
        if v > 0:
            it.scale *= target / v


def align(items, how: str):
    """Lines items up by their left, right, top or bottom edges, or their centres (hcenter / vcenter)."""
    items = [it for it in items if not it.locked]
    if len(items) < 2:
        return
    bs = [it.bounds() for it in items]
    if how == "left":
        x = min(b.left() for b in bs)
        for it, b in zip(items, bs):
            it.cx += x - b.left()
    elif how == "right":
        x = max(b.right() for b in bs)
        for it, b in zip(items, bs):
            it.cx += x - b.right()
    elif how == "top":
        y = min(b.top() for b in bs)
        for it, b in zip(items, bs):
            it.cy += y - b.top()
    elif how == "bottom":
        y = max(b.bottom() for b in bs)
        for it, b in zip(items, bs):
            it.cy += y - b.bottom()
    elif how == "hcenter":   # one column: centres on one vertical line
        x = sum(b.center().x() for b in bs) / len(bs)
        for it in items:
            it.cx = x
    elif how == "vcenter":   # one row: centres on one horizontal line
        y = sum(b.center().y() for b in bs) / len(bs)
        for it in items:
            it.cy = y


def distribute(items, axis: str):
    """Equal gaps between the items across (axis "x") or down ("y"), keeping the first and last in place."""
    items = [it for it in items if not it.locked]
    if len(items) < 3:
        return
    key = (lambda it: it.bounds().left()) if axis == "x" else (lambda it: it.bounds().top())
    items.sort(key=key)
    bs = [it.bounds() for it in items]
    if axis == "x":
        span = bs[-1].right() - bs[0].left()
        gap = (span - sum(b.width() for b in bs)) / (len(bs) - 1)
        x = bs[0].left()
        for it, b in zip(items, bs):
            it.cx += x - b.left()
            x += b.width() + gap
    else:
        span = bs[-1].bottom() - bs[0].top()
        gap = (span - sum(b.height() for b in bs)) / (len(bs) - 1)
        y = bs[0].top()
        for it, b in zip(items, bs):
            it.cy += y - b.top()
            y += b.height() + gap
