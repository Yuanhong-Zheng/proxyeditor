"""Benchmark inputs and render evidence without an edited reference video."""

from fractions import Fraction
from io import BytesIO
import json
from math import isfinite
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from threading import BoundedSemaphore

from PIL import Image, ImageDraw, ImageOps

from . import MAX_ALIGNMENT_FRAMES, quality
from .media import (
    FPS, HEIGHT, REVIEW_LABEL_HEIGHT, REVIEW_TILE, WIDTH,
    EvidenceImage, MediaCase, _decode_detail_frames, _detail_path,
    _scene_identity, _verify_staged_scene, _write_scene_seed, check_video,
    digest, expect_hash, read_json, validate_scope, write_json,
)


INPUT_VERSION = 1
PREPARATION_SLOTS = BoundedSemaphore(8)


def probe_video(path, *, count_frames=False):
    count = ["-count_frames"] if count_frames else []
    output = subprocess.check_output([
        "ffprobe", "-v", "error", "-threads", "1", *count, "-select_streams", "v:0",
        "-show_streams", "-show_format", "-of", "json", str(path),
    ], timeout=90)
    data = json.loads(output)
    if len(data["streams"]) != 1:
        raise ValueError(f"Expected an input video stream: {path}")
    stream = data["streams"][0]
    stream["container_duration"] = data["format"].get("duration")
    return stream


def active_rectangle(stream):
    width, height = stream["width"], stream["height"]
    sar = stream.get("sample_aspect_ratio", "1:1")
    aspect = Fraction(width, height)
    if sar not in (None, "N/A", "0:1", "1:1"):
        aspect *= Fraction(sar.replace(":", "/"))
    rotation = next((side["rotation"] for side in stream.get("side_data_list", [])
                     if "rotation" in side), 0)
    if rotation % 180 == 90:
        aspect = 1 / aspect
    if aspect >= Fraction(WIDTH, HEIGHT):
        width, height = WIDTH, max(2, int(WIDTH / aspect) // 2 * 2)
    else:
        width, height = max(2, int(HEIGHT * aspect) // 2 * 2), HEIGHT
    # yuv420p pads at even offsets. Record the exact raster offsets used by FFmpeg.
    return dict(x=(WIDTH - width) // 4 * 2, y=(HEIGHT - height) // 4 * 2,
                width=width, height=height)


def has_full_color_range(stream):
    return stream.get("color_range") == "pc" or stream.get("pix_fmt", "").startswith("yuvj")


def normalize_source(source, destination, rect, *, padding=0, full_range=False):
    if padding:
        filters = f"tpad=stop_mode=clone:stop={padding}"
    else:
        color = ":in_range=pc:out_range=tv" if full_range else ""
        filters = (f"setpts=PTS-STARTPTS,fps={FPS},scale={rect['width']}:{rect['height']}{color},"
                   f"pad={WIDTH}:{HEIGHT}:{rect['x']}:{rect['y']}:black,setsar=1")
    range_args = ["-color_range", "tv"] if full_range else []
    subprocess.run([
        "ffmpeg", "-v", "error", "-nostdin", "-threads", "1", "-i", str(source), "-map", "0:v:0",
        "-vf", filters, "-filter_threads", "1", "-an", "-sn", "-dn", "-c:v", "libx264",
        "-threads:v", "2", "-crf", "18", "-preset", "fast", "-pix_fmt", "yuv420p",
        *range_args, "-movflags", "+faststart", str(destination),
    ], check=True, capture_output=True, timeout=240)


def _profile_assets(source, reference, pending):
    stream = probe_video(source)
    rect = active_rectangle(stream)
    source_path = pending / "source.mp4"
    normalize_source(source, source_path, rect, full_range=has_full_color_range(stream))
    normalized = probe_video(source_path, count_frames=True)
    frames = int(normalized["nb_read_frames"])
    if frames < 5:
        raise ValueError(f"Expected at least five source frames after resampling: {source}")
    output_frames = 5 + 17 * ((frames - 5 + 16) // 17)
    check_video(source_path, frames=frames)
    condition = pending / "source_condition.mp4"
    if frames < output_frames:
        normalize_source(source_path, condition, rect, padding=output_frames - frames)
        check_video(condition, frames=output_frames)
    else:
        # Separate paths are used by the condition manifest and the source frame sampler.
        condition.hardlink_to(source_path)
    assets = {"source.mp4": digest(source_path), "source_condition.mp4": digest(condition)}
    reference_kind = None
    if reference is not None:
        reference_kind = _reference_attachment(reference, pending / "reference.png")
        assets["reference.png"] = digest(pending / "reference.png")
    return dict(active_rect=rect, original_frame_count=frames, aligned_frame_count=output_frames,
                videos=assets, reference_kind=reference_kind)


def _reference_attachment(reference, destination):
    if reference.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp"):
        with Image.open(reference) as original:
            image = ImageOps.contain(ImageOps.exif_transpose(original).convert("RGB"), (WIDTH, HEIGHT))
        image.save(destination)
        return "image"
    stream = probe_video(reference)
    durations = (stream.get("duration"), stream.get("container_duration"))
    duration = next((float(value) for value in durations if value not in (None, "N/A")), 0)
    if not isfinite(duration) or duration <= 0:
        raise ValueError(f"Invalid official reference duration: {reference}")
    native_fps = float(Fraction(stream["avg_frame_rate"])) if stream["avg_frame_rate"] != "0/0" else FPS
    tail = max(0, duration - 2 / max(1, native_fps))
    timestamps = [tail * step / 6 for step in range(7)] if tail else [0]
    tiles = []
    for timestamp in timestamps:
        output = subprocess.check_output([
            "ffmpeg", "-v", "error", "-nostdin", "-ss", f"{timestamp:.6f}",
            "-threads", "1", "-i", str(reference), "-map", "0:v:0", "-frames:v", "1",
            "-vf", "scale=320:180:force_original_aspect_ratio=decrease", "-filter_threads", "1",
            "-c:v", "png", "-threads:v", "1", "-f", "image2pipe", "pipe:1",
        ], timeout=60)
        with Image.open(BytesIO(output)) as frame:
            tiles.append((f"REFERENCE | {timestamp:.2f} s", frame.convert("RGB")))
    _sheet(tiles, destination)
    return "video"


def _sheet(tiles, path):
    width, height = REVIEW_TILE
    cell_height = height + REVIEW_LABEL_HEIGHT
    columns = min(4, len(tiles))
    rows = (len(tiles) + columns - 1) // columns
    canvas = Image.new("RGB", (columns * width, rows * cell_height), "#142833")
    draw = ImageDraw.Draw(canvas)
    for i, (label, image) in enumerate(tiles):
        x, y = (i % columns) * width, (i // columns) * cell_height
        thumb = ImageOps.contain(image, REVIEW_TILE)
        draw.text((x + 5, y + 3), label, fill="white")
        canvas.paste(thumb, (x + (width - thumb.width) // 2, y + REVIEW_LABEL_HEIGHT))
    canvas.save(path)


class InferenceMediaCase(MediaCase):
    task_mode = "source_instruction"
    timeline_label = "source/output"

    @property
    def timeline_frames(self):
        return self.case["original_frame_count"]

    @property
    def output_frames(self):
        return self.case["aligned_frame_count"]

    def _validate_scope(self, plan):
        return validate_scope(plan, self.timeline_frames / FPS,
                              allow_empty_objects=self.case["track"] == "audio")

    def initial(self):
        return self.planning_targets([0, self.timeline_frames - 1]) + self._reference_images()

    def planning_targets(self, frames):
        return self._with_rulers(self._sample("source", frames), "source_frame_with_coordinate_rulers")

    def overview(self):
        last = self.timeline_frames - 1
        divisions = 8 if last >= 8 and quality.detailed_action(self.case) else 4
        frames = [round(last * part / divisions) for part in range(1, divisions)]
        return self._source_sheet(frames)

    def _source_sheet(self, frames):
        frames = sorted(set(frames))
        path = self.evidence / ("source-sheet-" + "-".join(map(str, frames)) + ".png")
        if not path.is_file():
            tiles = []
            for item in self._sample("source", frames):
                frame = item.frames[0]
                with Image.open(item.path) as image:
                    tiles.append((f"SOURCE | F{frame} | {frame / FPS:.3f} s", image.convert("RGB")))
            with TemporaryDirectory(dir=path.parent, prefix=".source-sheet-") as tmp:
                pending = Path(tmp) / path.name
                _sheet(tiles, pending)
                pending.replace(path)
        return [EvidenceImage.from_file(path, "source_sheet", frames)]

    def _reference_images(self):
        kind = self.prepared["reference_kind"]
        if kind is None:
            return []
        path = self.core / "reference.png"
        expected = self.prepared["videos"][path.name]
        expect_hash(path, expected)
        role = "reference_timeline" if kind == "video" else "reference_image"
        # Reference times belong to the reference clip; its sheet carries its own labels.
        return [EvidenceImage(path, role, (), expected)]

    def review_context(self, frames=None):
        return (self._source_sheet(frames) if frames else self.overview()) + self._reference_images()

    def person_targets(self, plan):
        # Inference placements describe future output, so there are no observed placement crops.
        return []

    def zoom_reference(self):
        return None

    def luma_advisory(self, label):
        return None

    def _complete_review_evidence(self, directory, receipt, plan):
        if receipt["mode"] != "video" or not plan.get("review_detail"):
            return
        regions = plan["review_detail"]
        frames = [region["frame"] for region in regions]
        pixels = _decode_detail_frames(directory / "candidate.mp4", frames)
        details = []
        for region in regions:
            frame = region["frame"]
            path = _detail_path(directory, frame)
            pixels[frame].crop(tuple(region["box"])).save(path)
            details.append({**region, "sha256": digest(path)})
        receipt["review_detail"] = details

    def _review_images(self, directory, receipt):
        candidate = directory / "candidate.png"
        expect_hash(candidate, receipt["candidate_sha256"])
        images = [EvidenceImage(candidate, "candidate_sheet", tuple(receipt["frames"]),
                                receipt["candidate_sha256"])]
        for region in receipt.get("review_detail", []):
            frame = region["frame"]
            path = _detail_path(directory, frame)
            expect_hash(path, region["sha256"])
            images.append(EvidenceImage(path, "candidate_native_pixel_detail", (frame,), region["sha256"]))
        return images


def stage_inference(row, workdir):
    """Freeze source and optional reference inputs and seed an independently audited scene."""
    source = Path(row["source_video"]).resolve()
    reference = Path(row["reference"]).resolve() if row.get("reference") is not None else None
    if not source.is_file():
        raise FileNotFoundError(f"Source video not found: {source}")
    if reference is not None and not reference.is_file():
        raise FileNotFoundError(f"Reference asset not found: {reference}")
    track = row.get("track") or ("reference" if reference is not None else "general")
    inputs = dict(input_version=INPUT_VERSION, id=str(row["id"]),
                  category_key=str(row.get("category_key") or track),
                  track=track, original_prompt_en=str(row["original_prompt_en"]),
                  source_video=str(source), source_sha256=digest(source),
                  reference=str(reference) if reference is not None else None,
                  reference_sha256=digest(reference) if reference is not None else None)
    workdir = Path(workdir).resolve()
    workdir.mkdir(parents=True, exist_ok=True)
    scene, core = workdir / "scene", workdir / "inputs"
    (workdir / "evidence").mkdir(exist_ok=True)
    if core.exists():
        receipt = read_json(core / "prepared.json")
    else:
        with PREPARATION_SLOTS, TemporaryDirectory(dir=workdir, prefix=".inference-stage-") as tmp:
            pending = Path(tmp) / "inputs"
            pending.mkdir()
            assets = _profile_assets(source, reference, pending)
            settings = _inference_settings(inputs, assets)
            scene_identity, runtime, geometry = _scene_identity(settings)
            fixed = _write_scene_seed(scene, settings, inputs, runtime, geometry)
            expect_hash(source, inputs["source_sha256"])
            if reference is not None:
                expect_hash(reference, inputs["reference_sha256"])
            receipt = dict(inputs, **assets, **scene_identity, fixed=fixed)
            write_json(pending / "prepared.json", receipt)
            pending.rename(core)
    settings = _inference_settings(inputs, receipt)
    scene_identity, _, _ = _scene_identity(settings)
    case = dict(inputs, original_frame_count=receipt["original_frame_count"],
                aligned_frame_count=receipt["aligned_frame_count"],
                condition_video=str(core / "source_condition.mp4"),
                condition_sha256=receipt["videos"]["source_condition.mp4"],
                reference_kind=receipt["reference_kind"])
    media = InferenceMediaCase(workdir, case)
    _verify_staged_scene(media, dict(inputs, **scene_identity))
    return media


def _inference_settings(inputs, assets):
    frames, aligned = assets["original_frame_count"], assets["aligned_frame_count"]
    if (not 5 <= frames <= aligned or aligned != 5 + 17 * ((frames - 5 + 16) // 17)):
        raise ValueError("Invalid source timeline or output alignment")
    # Names consumed by the frozen rendering protocol. The benchmark case has no target input.
    return dict(width=WIDTH, height=HEIGHT, fps=FPS, frames=aligned, target_duration=frames / FPS,
                target_original_frame_count=frames, padding_frames=aligned - frames,
                active_rect=assets["active_rect"], audit_edit_objects=True, publish_preview_evidence=True,
                alignment_frame_limit=MAX_ALIGNMENT_FRAMES, audit_depth_of_field=True,
                allow_empty_audio_scope=inputs["track"] == "audio")
