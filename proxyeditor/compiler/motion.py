"""Measure a supported zoom from actual frames, with no quality verdict.

Use the CLI in an isolated CVM process so the one-thread OpenCV setting stays
local to this diagnostic. A successful command emits JSON null when the frames
lack spatial or temporal support for a full-frame similarity transform.
"""

import argparse
from dataclasses import dataclass
from itertools import pairwise
import json
import math
import os
from pathlib import Path
import subprocess

if __name__ == "__main__":
    for thread_limit in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ[thread_limit] = "1"

import cv2
import numpy as np


ANALYSIS_MAX_SIDE = 480
GRID_SIZE = 4
CORNERS_PER_TILE = 24
MIN_INLIERS = 28
MIN_TILES = 6
MIN_TRACK_FRACTION = 0.22
MIN_CONSENSUS_FRACTION = 0.55
MAX_FB_ERROR = 0.95
RANSAC_RESIDUAL = 1.6
MAX_SCALE_DISAGREEMENT = 0.015
MAX_CENTER_DISAGREEMENT = 0.018
MAX_ROTATION_DISAGREEMENT = math.radians(1)
DECODE_TIMEOUT = 25


@dataclass(frozen=True)
class SimilarityFit:
    matrix: np.ndarray
    inliers: int
    tiles: int
    track_fraction: float
    consensus_fraction: float
    residual_p95: float
    scale_holdout_error: float
    center_holdout_error: float


def _decode_frames(video, frame_ids, active_rect, ffmpeg):
    x, y, width, height = active_rect
    ratio = ANALYSIS_MAX_SIDE / max(width, height)
    out_width, out_height = round(width * ratio), round(height * ratio)
    if min(out_width, out_height) < 32:
        return None
    selector = "+".join(fr"eq(n\,{frame})" for frame in frame_ids)
    filters = (
        f"select={selector},crop={width}:{height}:{x}:{y}:exact=1,"
        f"scale={out_width}:{out_height}:flags=area,format=gray"
    )
    try:
        raw = subprocess.run(
            [str(ffmpeg), "-nostdin", "-v", "error", "-threads", "1", "-i", str(video),
             "-map", "0:v:0", "-vf", filters, "-an", "-sn", "-dn", "-filter_threads", "1",
             "-threads", "1", "-fps_mode", "passthrough", "-frames:v", str(len(frame_ids)),
             "-f", "rawvideo", "-"],
            check=True, capture_output=True, timeout=DECODE_TIMEOUT,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    if len(raw) != len(frame_ids) * out_width * out_height:
        return None
    return np.frombuffer(raw, dtype=np.uint8).reshape(len(frame_ids), out_height, out_width)


def _grid_corners(frame):
    height, width = frame.shape
    points, tiles = [], []
    for row in range(GRID_SIZE):
        for column in range(GRID_SIZE):
            x0 = max(4, round(column * width / GRID_SIZE))
            y0 = max(4, round(row * height / GRID_SIZE))
            x1 = min(width - 4, round((column + 1) * width / GRID_SIZE))
            y1 = min(height - 4, round((row + 1) * height / GRID_SIZE))
            corners = cv2.goodFeaturesToTrack(
                frame[y0:y1, x0:x1], CORNERS_PER_TILE, 0.012, 6, blockSize=5,
            )
            if corners is not None:
                points.extend(corners[:, 0] + np.array([x0, y0], dtype=np.float32))
                tiles.extend([row * GRID_SIZE + column] * len(corners))
    return np.asarray(points, dtype=np.float32).reshape(-1, 1, 2), np.asarray(tiles)


def _refit(source, target):
    """Least-squares similarity without a threaded linear-algebra solve."""
    source = source.astype(np.float64, copy=False)
    target = target.astype(np.float64, copy=False)
    centre_source, centre_target = source.mean(axis=0), target.mean(axis=0)
    u, v = source - centre_source, target - centre_target
    energy = float(np.sum(u * u))
    if energy <= 0:
        return None
    a = float(np.sum(u * v)) / energy
    b = float(np.sum(u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0])) / energy
    linear = np.array([[a, -b], [b, a]])
    shift = centre_target - linear @ centre_source
    return np.array([[a, -b, shift[0]], [b, a, shift[1]], [0, 0, 1]])


def _parameters(matrix, shape):
    height, width = shape
    scale = math.hypot(matrix[0, 0], matrix[1, 0])
    rotation = math.atan2(matrix[1, 0], matrix[0, 0])
    center = np.array([width / 2, height / 2, 1])
    shift = (matrix @ center - center)[:2] / [width, height]
    return scale, rotation, shift


def _fit(first, second):
    height, width = first.shape
    starts, tiles = _grid_corners(first)
    if len(starts) < MIN_INLIERS:
        return None
    options = {"winSize": (25, 25), "maxLevel": 3}
    forward, status, _ = cv2.calcOpticalFlowPyrLK(first, second, starts, None, **options)
    if forward is None or status is None:
        return None
    backward, reverse_status, _ = cv2.calcOpticalFlowPyrLK(second, first, forward, None, **options)
    if backward is None or reverse_status is None:
        return None
    p, q = starts[:, 0], forward[:, 0]
    valid = (status[:, 0] > 0) & (reverse_status[:, 0] > 0)
    valid &= np.linalg.norm(backward[:, 0] - p, axis=1) < MAX_FB_ERROR
    valid &= (q[:, 0] >= 4) & (q[:, 0] < width - 4) & (q[:, 1] >= 4) & (q[:, 1] < height - 4)
    p, q, tiles = p[valid], q[valid], tiles[valid]
    retained = len(p) / len(starts)
    if len(p) < MIN_INLIERS or retained < MIN_TRACK_FRACTION:
        return None

    cv2.setRNGSeed(2147036)
    matrix, accepted = cv2.estimateAffinePartial2D(
        p, q, method=cv2.RANSAC, ransacReprojThreshold=RANSAC_RESIDUAL,
        confidence=0.999, maxIters=1000, refineIters=15,
    )
    if matrix is None or accepted is None:
        return None
    inliers = accepted[:, 0] > 0
    ratio = float(inliers.mean())
    p, q, tiles = p[inliers], q[inliers], tiles[inliers]
    if len(p) < MIN_INLIERS or ratio < MIN_CONSENSUS_FRACTION:
        return None
    groups, counts = np.unique(tiles, return_counts=True)
    supported = groups[counts >= 3]
    spread = np.ptp(p, axis=0) / [width, height]
    if len(supported) < MIN_TILES or spread[0] < 0.48 or spread[1] < 0.40:
        return None

    fit = _refit(p, q)
    if fit is None:
        return None
    scale, _, shift = _parameters(fit, first.shape)
    if not math.isfinite(scale) or scale <= 0:
        return None
    scale_error, center_error = 0.0, 0.0
    for tile in supported:
        keep = tiles != tile
        held = _refit(p[keep], q[keep])
        if held is None:
            return None
        held_scale, _, held_shift = _parameters(held, first.shape)
        scale_error = max(scale_error, abs(held_scale - scale))
        center_error = max(center_error, float(np.max(np.abs(held_shift - shift))))
    if scale_error > MAX_SCALE_DISAGREEMENT or center_error > MAX_CENTER_DISAGREEMENT:
        return None
    prediction = p @ fit[:2, :2].T + fit[:2, 2]
    residual_p95 = float(np.percentile(np.linalg.norm(q - prediction, axis=1), 95))
    if residual_p95 > RANSAC_RESIDUAL:
        return None
    return SimilarityFit(fit, len(p), len(supported), retained, ratio, residual_p95,
                         scale_error, center_error)


def measure_zoom(video, *, frame_ids, active_rect, canvas, ffmpeg="ffmpeg"):
    """Return a robust diagnostic or None. Call in an isolated CVM subprocess.

    Supply five increasing frame IDs starting at zero, all before target padding.
    The active rectangle and canvas are the frozen render/input layout, in pixels.
    """
    frame_ids, active_rect, canvas = tuple(frame_ids), tuple(active_rect), tuple(canvas)
    if (len(frame_ids) != 5 or frame_ids[0] != 0
            or any(type(i) is not int for i in frame_ids)
            or any(b <= a for a, b in pairwise(frame_ids))):
        raise ValueError("Pass five unique ascending integer frame IDs starting at zero")
    if (len(active_rect) != 4 or len(canvas) != 2
            or any(type(i) is not int for i in (*active_rect, *canvas))):
        raise ValueError("Pass integer active rectangle and canvas dimensions")
    x, y, w, h = active_rect
    width, height = canvas
    if not (0 <= x < x + w <= width and 0 <= y < y + h <= height):
        raise ValueError("The active rectangle must lie within the normalized canvas")

    frames = _decode_frames(video, frame_ids, active_rect, ffmpeg)
    if frames is None:
        return None
    adjacent = [_fit(a, b) for a, b in pairwise(frames)]
    if any(row is None for row in adjacent):
        return None
    direct = [adjacent[0], *(_fit(frames[0], later) for later in frames[2:])]
    if any(row is None for row in direct):
        return None

    scales, rotations, shifts = [1.0], [0.0], [[0.0, 0.0]]
    accumulated = np.eye(3)
    max_chain_scale_error, max_chain_shift_error, max_chain_rotation_error = 0.0, 0.0, 0.0
    shape = frames[0].shape
    for segment, reference in zip(adjacent, direct):
        accumulated = segment.matrix @ accumulated
        scale, angle, shift = _parameters(reference.matrix, shape)
        chain_scale, chain_angle, chain_shift = _parameters(accumulated, shape)
        log_scale_error = abs(math.log(scale / chain_scale))
        shift_error = float(np.max(np.abs(shift - chain_shift)))
        angle_error = abs(math.remainder(angle - chain_angle, 2 * math.pi))
        if (log_scale_error > MAX_SCALE_DISAGREEMENT or shift_error > MAX_CENTER_DISAGREEMENT
                or angle_error > MAX_ROTATION_DISAGREEMENT):
            return None
        max_chain_scale_error = max(max_chain_scale_error, log_scale_error)
        max_chain_shift_error = max(max_chain_shift_error, shift_error)
        max_chain_rotation_error = max(max_chain_rotation_error, angle_error)
        scales.append(scale)
        rotations.append(math.degrees(angle))
        shifts.append(shift.tolist())

    fits = [*adjacent, *direct]
    return {
        "frame_ids": list(frame_ids),
        "scale_track": scales,
        "rotation_deg": rotations,
        "center_shift_xy": shifts,
        "confidence": {
            "method": "spatial_lk_similarity_with_short_hop_agreement",
            "analysis_size": [shape[1], shape[0]],
            "min_inlier_tracks": min(row.inliers for row in fits),
            "min_support_tiles": min(row.tiles for row in fits),
            "min_track_retention": min(row.track_fraction for row in fits),
            "min_consensus_fraction": min(row.consensus_fraction for row in fits),
            "max_residual_p95_px": max(row.residual_p95 for row in fits),
            "max_scale_holdout_error": max(row.scale_holdout_error for row in fits),
            "max_center_holdout_error": max(row.center_holdout_error for row in fits),
            "max_direct_chain_log_scale_error": max_chain_scale_error,
            "max_direct_chain_center_error": max_chain_shift_error,
            "max_direct_chain_rotation_deg_error": math.degrees(max_chain_rotation_error),
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path)
    parser.add_argument("--frame-ids", nargs=5, type=int, required=True)
    parser.add_argument("--active-rect", nargs=4, type=int, required=True, metavar=("X", "Y", "W", "H"))
    parser.add_argument("--canvas", nargs=2, type=int, required=True, metavar=("W", "H"))
    parser.add_argument("--ffmpeg", default="ffmpeg")
    args = parser.parse_args()
    cv2.setNumThreads(1)
    cv2.ocl.setUseOpenCL(False)
    try:
        result = measure_zoom(args.video, frame_ids=args.frame_ids, active_rect=args.active_rect,
                              canvas=args.canvas, ffmpeg=args.ffmpeg)
    except ValueError as error:
        parser.error(str(error))
    except cv2.error:
        result = None
    print(json.dumps(result, allow_nan=False, separators=(",", ":")))


if __name__ == "__main__":
    main()
