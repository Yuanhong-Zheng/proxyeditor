"""Advisory temporal brightness comparison on trusted, time-matched sheets."""

from bisect import bisect_right
from itertools import accumulate
from math import ceil, floor

from PIL import Image, ImageChops


GRID = 6
STABLE_TARGET_DELTA = 8
SUSTAINED_CANDIDATE_DELTA = 24
MIN_ADJACENT_CELLS = 3


def _active_panel(active_rect, canvas, tile, label_height):
    """Map the full-canvas active rect into the trusted renderer's thumbnail."""
    canvas_width, canvas_height = canvas
    tile_width, tile_height = tile
    scale = min(tile_width / canvas_width, tile_height / canvas_height)
    width, height = round(canvas_width * scale), round(canvas_height * scale)
    x, y, w, h = (active_rect[key] for key in ("x", "y", "width", "height"))
    left = (tile_width - width) // 2
    return (
        left + ceil(x * width / canvas_width),
        label_height + ceil(y * height / canvas_height),
        left + floor((x + w) * width / canvas_width),
        label_height + floor((y + h) * height / canvas_height),
    )


def _panels(path, size, tile_width, active, count):
    with Image.open(path) as sheet:
        if sheet.size != size:
            return None
        x0, y0, x1, y1 = active
        return [
            sheet.crop((x0 + i * tile_width, y0, x1 + i * tile_width, y1)).convert("L")
            for i in range(count)
        ]


def _median(image, box):
    totals = list(accumulate(image.crop(box).histogram()))
    count = totals[-1]
    return (bisect_right(totals, (count - 1) // 2) + bisect_right(totals, count // 2)) / 2


def _connected(cells):
    remaining = set(cells)
    while remaining:
        first = min(remaining)
        remaining.remove(first)
        group = [first]
        for x, y in group:
            for neighbor in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
                if neighbor in remaining:
                    remaining.remove(neighbor)
                    group.append(neighbor)
        yield group


def _groups(target, candidate):
    width, height = target[0].size
    target_delta = [ImageChops.difference(target[0], frame) for frame in target[1:]]
    cells = {"brighter": {}, "darker": {}}
    for y in range(GRID):
        for x in range(GRID):
            box = (
                round(width * x / GRID), round(height * y / GRID),
                round(width * (x + 1) / GRID), round(height * (y + 1) / GRID),
            )
            if any(_median(delta, box) > STABLE_TARGET_DELTA for delta in target_delta):
                continue
            target_base = _median(target[0], box)
            target_shift = [_median(frame, box) - target_base for frame in target[1:]]
            if max(map(abs, target_shift)) > STABLE_TARGET_DELTA:
                continue
            candidate_base = _median(candidate[0], box)
            candidate_shift = [_median(frame, box) - candidate_base for frame in candidate[-2:]]
            if min(candidate_shift) >= SUSTAINED_CANDIDATE_DELTA:
                cells["brighter"][x, y] = (target_shift[-1], candidate_shift[-1])
            if max(candidate_shift) <= -SUSTAINED_CANDIDATE_DELTA:
                cells["darker"][x, y] = (target_shift[-1], candidate_shift[-1])

    result = []
    for direction, samples in cells.items():
        for group in _connected(samples):
            if len(group) < MIN_ADJACENT_CELLS:
                continue
            xs, ys = zip(*group)
            target_end, candidate_end = zip(*(samples[cell] for cell in group))
            result.append({
                "direction": direction,
                "cell_count": len(group),
                "bounds_xyxy": [
                    round(value / GRID, 3)
                    for value in (min(xs), min(ys), max(xs) + 1, max(ys) + 1)
                ],
                "target_end_delta": [min(target_end), max(target_end)],
                "candidate_end_delta": [min(candidate_end), max(candidate_end)],
            })
    return sorted(result, key=lambda row: (-row["cell_count"], row["bounds_xyxy"]))


def brightness_leakage(target_sheet, candidate_sheet, *, frame_ids, active_rect, canvas,
                       tile, label_height):
    """Report connected, sustained candidate shifts where the paired target stays stable."""
    if len(frame_ids) < 3:
        return None
    active = _active_panel(active_rect, canvas, tile, label_height)
    if min(active[2] - active[0], active[3] - active[1]) < GRID:
        return None
    size = (len(frame_ids) * tile[0], tile[1] + label_height)
    target = _panels(target_sheet, size, tile[0], active, len(frame_ids))
    candidate = _panels(candidate_sheet, size, tile[0], active, len(frame_ids))
    if target is None or candidate is None:
        return None
    groups = _groups(target, candidate)
    if not groups:
        return None
    return {
        "kind": "sustained_brightness_shift_in_stable_target",
        "frame_ids": list(frame_ids),
        "sustained_frame_ids": list(frame_ids[-2:]),
        "coordinate_space": "normalized_active_rect",
        "groups": groups,
    }
