"""Frozen color inputs and audited rendering for the V3 harness."""

from dataclasses import dataclass
import hashlib
import json
from math import ceil, floor
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps

from . import MAX_ALIGNMENT_FRAMES, quality
from .chroma_audit import check_scene_files, measure_video_chroma
from .luma import brightness_leakage
from ..engine.alignment import alignment_checks, alignment_digest, required_kinds
from ..engine.scene_scope import validate_plan as validate_scope
from ..engine.video import FPS, HEIGHT, WIDTH, check_video

ENGINE = Path(__file__).resolve().parents[1] / "engine"
PYTHON = Path(sys.executable)
STAGE_RUNTIME = Path(__file__).with_name("stage_runtime.js")
GEOMETRY_MODULES = ("pose_geometry.js", "surface_geometry.js", "depth_of_field.js", "actor_timeline.js")
ZOOM_DIAGNOSTIC = Path(__file__).with_name("motion.py")


def native_environment() -> dict[str, str]:
    """Build a clean CPU-only environment for headless Chromium rendering."""
    env = dict(
        os.environ,
        CUDA_VISIBLE_DEVICES="",
        PLAYWRIGHT_SKIP_BROWSER_GC="1",
        PYTHONUNBUFFERED="1",
    )
    extra_libs = os.environ.get("PROXYEDITOR_BROWSER_LIBS", "").strip()
    if extra_libs:
        env["LD_LIBRARY_PATH"] = f"{extra_libs}:{env.get('LD_LIBRARY_PATH', '')}".rstrip(":")
    return env
PROCEDURAL = {".html", ".js", ".mjs", ".css", ".json", ".glsl", ".wgsl"}
THUMBNAIL = (WIDTH, HEIGHT)
REVIEW_TILE = (320, 180)
REVIEW_LABEL_HEIGHT = 22
PAIRED_REVIEW_SHEET = "paired-review.png"
PAIRED_REVIEW_ROLE = "paired_target_above_white_model"
PERSON_DETAIL_SHEET = "person-detail.png"
REVIEW_DETAIL_ROLE = "paired_native_pixel_detail"
MAX_REVIEW_DETAILS = 3
SMALL_PROP = re.compile(r"\b(?:phone|glass|cup|bottle|rim|fingertips?|small object)s?\b", re.IGNORECASE)
REVIEW_MAX_RGB_DELTA = 16
REVIEW_MEAN_RGB_DELTA = 1.0
RULER_LEFT = 36
RULER_RIGHT = 18
RULER_BOTTOM = 24
ZOOM_COMMAND = re.compile(
    r"(?:^|[.!?]\s+)\s*(?:zoom(?:\s+the camera)?"
    r"|(?:apply|add|create|introduce|perform|use)\s+[^.?!;,]{0,64}\bzoom"
    r"|make\s+(?:the\s+)?camera\s+[^.?!;,]{0,28}\bzoom)[\s-]+(?:in|out)\b",
    re.IGNORECASE,
)
ZOOM_NEGATION = re.compile(
    r"\b(?:without|avoid|never|not|don't|no)\b[^.?!;]{0,55}\bzoom(?:s|ing)?\b",
    re.IGNORECASE,
)
RENDER_EXCEPTION = re.compile(r"^(?:[A-Za-z_]\w*\.)*[A-Z]\w*:")
SCENE_STACK_LOCATION = re.compile(r"/case/([^\s():]+\.js:\d+:\d+)")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def digest(path):
    hasher = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def expect_hash(path, expected):
    if not path.is_file() or digest(path) != expected:
        raise ValueError(f"Missing or changed artifact: {path}")


def _person_placements(plan, objects, planned_frames):
    placements = plan.get("person_placement", [])
    if not isinstance(placements, list):
        raise ValueError("person_placement must be an array of upright actor placements")
    people = {key for key, row in objects.items() if row.get("person") is True}
    sampled = {}
    for row in placements:
        if not isinstance(row, dict):
            raise ValueError("Each person_placement entry must be an object")
        if "person_id" in row:
            actor = row["person_id"]
        else:
            actor = row.get("id")
            if not isinstance(actor, str) or actor not in people:
                actor = row.get("person", actor)
        frame = row.get("frame")
        if not isinstance(actor, str) or actor not in people:
            raise ValueError(f"person_placement person_id must equal an approved person ID {sorted(people)}; "
                             f"received {actor!r}")
        if type(frame) is not int or frame not in planned_frames:
            raise ValueError(f"Placement for {actor} must use a reviewed target frame")
        lower = row.get("lower")
        if not isinstance(lower, dict) or lower.get("kind") not in ("feet", "waist"):
            raise ValueError(f"Placement for {actor} needs lower.kind feet or waist")
        values = (row.get("x"), row.get("head_top_y"), lower.get("y"))
        if (any(type(value) not in (int, float) or not 0 <= value <= 1 for value in values)
                or values[1] >= values[2]):
            raise ValueError(f"Placement for {actor} needs full-frame x and head_top_y < lower.y")
        frames = sampled.setdefault(actor, set())
        if frame in frames or len(frames) >= 3:
            raise ValueError(f"Use up to three distinct target frames for {actor} placements")
        frames.add(frame)
    return placements


def _person_detail_boxes(placements):
    by_frame = {}
    for pose in placements:
        center = pose["x"] * WIDTH
        top, bottom = pose["head_top_y"] * HEIGHT, pose["lower"]["y"] * HEIGHT
        span = bottom - top
        width = max(112, span * 1.12)
        detail_bottom = bottom if pose["lower"]["kind"] == "waist" else top + 0.68 * span
        by_frame.setdefault(pose["frame"], []).append(
            (center - width / 2, top - span * 0.13, center + width / 2, detail_bottom + span * 0.12))
    return {
        frame: (min(b[0] for b in boxes), min(b[1] for b in boxes),
                max(b[2] for b in boxes), max(b[3] for b in boxes))
        for frame, boxes in by_frame.items()
    }


def _clip_detail_box(box, active):
    left, top, right, bottom = box
    return (max(active[0], floor(left)), max(active[1], floor(top)),
            min(active[2], ceil(right)), min(active[3], ceil(bottom)))


def _review_detail_regions(plan, checks, placements, critical_events, rect, case):
    """Freeze at most three aligned crop positions from the observed target plan."""
    active = (rect["x"], rect["y"], rect["x"] + rect["width"], rect["y"] + rect["height"])
    requested = plan.get("review_detail", [])
    if not isinstance(requested, list) or len(requested) > MAX_REVIEW_DETAILS:
        raise ValueError("review_detail needs zero to three distinct frame regions")
    regions = {}
    for row in requested:
        if not isinstance(row, dict):
            raise ValueError("Each review_detail entry needs check, frame and box")
        check, frame, box = row.get("check"), row.get("frame"), row.get("box")
        if (not isinstance(check, str) or check not in checks or type(frame) is not int
                or frame not in checks[check]["frames"] or frame in regions):
            raise ValueError("Each review_detail frame must belong to its linked check and be distinct")
        if (not isinstance(box, list) or len(box) != 4
                or any(type(value) not in (int, float) or not 0 <= value <= 1 for value in box)
                or box[0] >= box[2] or box[1] >= box[3]):
            raise ValueError("review_detail box needs full-canvas [left,top,right,bottom] fractions")
        region = _clip_detail_box(tuple(value * size for value, size in zip(box, (WIDTH, HEIGHT) * 2)), active)
        if region[0] >= region[2] or region[1] >= region[3]:
            raise ValueError("review_detail box must include visible target pixels inside the active area")
        regions[frame] = region
    if regions:
        return [{"frame": frame, "box": list(regions[frame])} for frame in sorted(regions)]

    # Keep the decisive frame even when a pose was recorded only before or after it.
    close_checks = [check for kind in ("contact", "gaze") for check in checks.values()
                    if check["kind"] == kind]
    priority = [check["frames"][len(check["frames"]) // 2] for check in close_checks]
    if not priority and (case.get("category_key") == "Te_Facial_expression_change"
                         or SMALL_PROP.search(case["original_prompt_en"])):
        priority = [next(iter(critical_events.values()))["frame"]]
    poses = _person_detail_boxes(placements)
    chosen = [frame for frame in priority if frame in poses or frame == priority[0]]
    if poses:
        times = sorted(poses)
        chosen.extend((times[0], times[-1], times[len(times) // 2]))
    for frame in list(dict.fromkeys(chosen))[:MAX_REVIEW_DETAILS]:
        box = _clip_detail_box(poses.get(frame, active), active)
        if box[0] < box[2] and box[1] < box[3]:
            regions[frame] = box
        elif priority and frame == priority[0]:
            regions[frame] = active
    return [{"frame": frame, "box": list(regions[frame])} for frame in sorted(regions)]


@dataclass(frozen=True)
class EvidenceImage:
    path: Path
    role: str
    frames: tuple[int, ...]
    sha256: str

    @classmethod
    def from_file(cls, path, role, frames):
        return cls(path, role, tuple(frames), digest(path))


class RenderError(RuntimeError):
    """The scene could not be rendered or its rendered output failed audit."""


def _decode_detail_frames(video, frames):
    filters = "select=" + "+".join(f"eq(n\\,{frame})" for frame in frames)
    raw = subprocess.run([
        "ffmpeg", "-nostdin", "-v", "error", "-threads", "1", "-i", str(video), "-an",
        "-filter_threads", "1", "-vf", filters, "-fps_mode", "passthrough",
        "-frames:v", str(len(frames)), "-threads:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1",
    ], check=True, capture_output=True, timeout=60).stdout
    size = WIDTH * HEIGHT * 3
    if len(raw) != size * len(frames):
        raise RenderError(f"Detail extraction did not preserve requested frame IDs in {video.name}")
    return {frame: Image.frombytes("RGB", (WIDTH, HEIGHT), raw[index * size:(index + 1) * size])
            for index, frame in enumerate(frames)}


def _detail_path(directory, frame):
    return directory / f"review-detail-{frame:04d}.png"


def _write_detail_pair(target, candidate, destination, frame, box):
    target_crop, candidate_crop = target.crop(box), candidate.crop(box)
    width, height = target_crop.size
    panel_height = height + REVIEW_LABEL_HEIGHT
    canvas_width = max(width, 210)
    sheet = Image.new("RGB", (canvas_width, 2 * panel_height), "#142833")
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default(size=12)
    for label, crop, top in (("TARGET DETAIL", target_crop, 0),
                             ("WHITE MODEL DETAIL", candidate_crop, panel_height)):
        draw.text((5, top + 3), f"{label} | F{frame} | {frame / FPS:.3f} s", font=font, fill="white")
        sheet.paste(crop, ((canvas_width - width) // 2, top + REVIEW_LABEL_HEIGHT))
    sheet.save(destination)


def _preview_chroma(path):
    with Image.open(path) as image:
        red, green, blue = image.convert("RGB").split()
    maximum = max(ImageChops.difference(a, b).getextrema()[1]
                  for a, b in ((red, green), (red, blue), (green, blue)))
    return {"max_channel_difference": maximum}


def _write_paired_review_sheet(target, candidate, destination, frames):
    """Copy the raw tile pixels into timestamp-labeled target and candidate pairs."""
    width, height = REVIEW_TILE
    cell_height = height + REVIEW_LABEL_HEIGHT
    columns = 2 if len(frames) == 4 else min(3, len(frames))
    rows = (len(frames) + columns - 1) // columns
    paired = Image.new("RGB", (columns * width, rows * 2 * cell_height), "#142833")
    draw = ImageDraw.Draw(paired)
    font = ImageFont.load_default(size=14)
    expected_size = (len(frames) * width, cell_height)
    with Image.open(target) as target_sheet, Image.open(candidate) as candidate_sheet:
        for sheet in (target_sheet, candidate_sheet):
            if sheet.size != expected_size:
                raise ValueError(f"Unexpected review sheet dimensions: {sheet.filename}")
        for index, frame in enumerate(frames):
            row, column = divmod(index, columns)
            left, top = column * width, row * 2 * cell_height
            panel = (index * width, REVIEW_LABEL_HEIGHT, (index + 1) * width, cell_height)
            for label, sheet, y in (
                ("COLOR TARGET", target_sheet, top),
                ("WHITE MODEL", candidate_sheet, top + cell_height),
            ):
                draw.text((left + 5, y + 3), f"{label} | F{frame} | {frame / FPS:.3f} s",
                          font=font, fill="white")
                paired.paste(sheet.crop(panel), (left, y + REVIEW_LABEL_HEIGHT))
    paired.save(destination)


def paired_review_image(directory, receipt):
    path = directory / PAIRED_REVIEW_SHEET
    checksum = receipt["paired_review_sha256"]
    expect_hash(path, checksum)
    return EvidenceImage(path, PAIRED_REVIEW_ROLE, tuple(receipt["frames"]), checksum)


def verified_render_sheets(directory, receipt):
    target = directory / "target.jpg"
    candidate = directory / "candidate.png"
    expect_hash(target, receipt["target_sha256"])
    expect_hash(candidate, receipt["candidate_sha256"])
    return target, candidate


def _sheet_difference(preview_path, encoded_path, frame_ids):
    width, height = REVIEW_TILE
    expected_size = (width * len(frame_ids), height + REVIEW_LABEL_HEIGHT)
    channel_samples = width * height * 3
    frames = []
    total = 0
    with Image.open(preview_path) as preview, Image.open(encoded_path) as encoded:
        if preview.size != expected_size or encoded.size != expected_size:
            raise ValueError("Rendered sheets do not contain the expected frame panels")
        for column, frame in enumerate(frame_ids):
            panel = (column * width, REVIEW_LABEL_HEIGHT, (column + 1) * width, expected_size[1])
            difference = ImageChops.difference(
                preview.crop(panel).convert("RGB"), encoded.crop(panel).convert("RGB"),
            )
            delta = sum((code % 256) * count for code, count in enumerate(difference.histogram()))
            total += delta
            frames.append({
                "frame": frame,
                "max_absolute_rgb": max(high for _, high in difference.getextrema()),
                "mean_absolute_rgb": delta / channel_samples,
            })
    return {
        "max_absolute_rgb": max(frame["max_absolute_rgb"] for frame in frames),
        "mean_absolute_rgb": total / (channel_samples * len(frames)),
        "frames": frames,
    }


def _renderer_diagnostic(log, exit_code):
    lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
    for index in range(len(lines) - 1, -1, -1):
        message = lines[index]
        if not RENDER_EXCEPTION.match(message):
            continue
        for line in lines[index + 1:]:
            location = SCENE_STACK_LOCATION.search(line)
            if location:
                return f"{message} at case/{location[1]}"
        return message
    return next((line.strip() for line in reversed(lines) if line.strip()),
                f"renderer exited with status {exit_code}")


def _render(scene, mode, frames, log):
    command = [
        str(PYTHON), "-B", str(ENGINE / "render.py"),
        mode, "--scene", str(scene),
    ]
    if mode == "preview":
        command += ["--times", ",".join(str(frame / FPS) for frame in frames)]
    with log.open("wb") as output:
        child = subprocess.Popen(command, env=native_environment(), start_new_session=True,
                                 stdout=output, stderr=subprocess.STDOUT)
        try:
            code = child.wait(timeout=420)
        except BaseException:
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            child.wait()
            raise
    if code != 0:
        raise RenderError("Trusted renderer rejected the scene. " + _renderer_diagnostic(log, code))


class MediaCase:
    task_mode = "paired_target"
    timeline_label = "target"

    def __init__(self, workdir, case):
        self.workdir = workdir
        self.scene = workdir / "scene"
        self.case = case
        self.plan = self.scene / "edit_plan.json"
        self.evidence = workdir / "evidence"
        self.core = workdir / "inputs"
        self.prepared = read_json(self.core / "prepared.json")

    @property
    def timeline_frames(self):
        return self.case["target_original_frame_count"]

    @property
    def output_frames(self):
        return self.case["target_aligned_frame_count"]

    def _validate_scope(self, plan):
        return validate_scope(plan, self.timeline_frames / FPS)

    def _sample(self, role, frames):
        count = self.case["target_original_frame_count" if role == "target" else "original_frame_count"]
        if not frames or any(type(frame) is not int or not 0 <= frame < count for frame in frames):
            raise ValueError(f"Select {role} frames from 0 through {count - 1}")
        frames = sorted(set(frames))
        folder = self.evidence / "observations"
        folder.mkdir(exist_ok=True)
        images = {frame: folder / f"{role}-{frame:04d}.jpg" for frame in frames}
        missing = [index for index, path in images.items() if not path.is_file()]
        if missing:
            video = self.core / f"{role}.mp4"
            expect_hash(video, self.prepared["videos"][video.name])
            with TemporaryDirectory(dir=folder) as temp:
                temp = Path(temp)
                select = "+".join(f"eq(n\\,{index})" for index in missing)
                subprocess.run([
                    "ffmpeg", "-nostdin", "-v", "error", "-threads", "1", "-i", str(video),
                    "-vf", f"select={select},scale={THUMBNAIL[0]}:{THUMBNAIL[1]}",
                    "-filter_threads", "1", "-fps_mode", "passthrough", "-q:v", "3",
                    "-c:v", "mjpeg", "-threads", "1", str(temp / "%03d.jpg"),
                ], check=True, capture_output=True, timeout=60)
                files = sorted(temp.glob("*.jpg"))
                if len(files) != len(missing):
                    raise ValueError("Target/source frame extraction did not match the requested timeline")
                for frame, path in zip(missing, files):
                    path.replace(images[frame])
        return [EvidenceImage.from_file(images[frame], f"{role}_frame", [frame])
                for frame in frames]

    def initial(self):
        return self._sample("source", [0]) + self.planning_targets(
            [0, self.case["target_original_frame_count"] - 1],
        )

    def planning_targets(self, frames):
        return self._with_rulers(self.target(frames), "target_frame_with_coordinate_rulers")

    def _with_rulers(self, observations, role):
        ruled = []
        for item in observations:
            path = item.path.with_name(f"{item.path.stem}-rulers.png")
            if not path.is_file():
                with Image.open(item.path) as source:
                    frame = source.convert("RGB")
                width, height = frame.size
                board = Image.new("RGB", (RULER_LEFT + width + RULER_RIGHT,
                                          height + RULER_BOTTOM), "#eeeeee")
                board.paste(frame, (RULER_LEFT, 0))
                draw = ImageDraw.Draw(board)
                for tick in range(11):
                    fraction = tick / 10
                    y = round(fraction * (height - 1))
                    x = RULER_LEFT + round(fraction * (width - 1))
                    draw.line((RULER_LEFT - 7, y, RULER_LEFT - 1, y), fill="#25323c")
                    draw.text((RULER_LEFT - 10, min(height - 7, max(7, y))),
                              f"{fraction:.1f}", fill="#25323c", anchor="rm")
                    draw.line((x, height, x, height + 5), fill="#25323c")
                    draw.text((x, height + 7), f"{fraction:.1f}", fill="#25323c", anchor="mt")
                with TemporaryDirectory(dir=path.parent, prefix=".rulers-") as temp:
                    pending = Path(temp) / path.name
                    board.save(pending)
                    pending.replace(path)
            ruled.append(EvidenceImage.from_file(path, role, item.frames))
        return ruled

    def overview(self):
        """Show the interior timeline with extra sampling for edited actions."""
        last = self.case["target_original_frame_count"] - 1
        if last >= 8 and quality.detailed_action(self.case):
            frames = [round(last * part / 8) for part in range(1, 8)]
            path = self.evidence / "overview-action.jpg"
            if not path.is_file():
                self._action_overview(frames, path)
            return [EvidenceImage.from_file(path, "target_action_timeline", frames)]
        frames = [round(last * part / 4) for part in (1, 2, 3)]
        if len(set(frames)) != 3 or not 0 < frames[0] < frames[-1] < last:
            raise ValueError("Three distinct intermediate frames require at least five target frames")
        path = self.evidence / "overview.jpg"
        if not path.is_file():
            with TemporaryDirectory(dir=self.evidence, prefix=".overview-") as folder:
                pending = Path(folder) / path.name
                self._target_sheet(frames, pending)
                pending.replace(path)
        return [EvidenceImage.from_file(path, "target_sheet", frames)]

    def _action_overview(self, frames, path):
        width, height = REVIEW_TILE
        row_height = height + REVIEW_LABEL_HEIGHT
        sheet = Image.new("RGB", (4 * width, 2 * row_height), "#142833")
        rect = self.prepared["active_rect"]
        draw = ImageDraw.Draw(sheet)
        for index, item in enumerate(self.target(frames)):
            x, y = (index % 4) * width, (index // 4) * row_height
            with Image.open(item.path) as frame:
                left = round(rect["x"] * frame.width / WIDTH)
                top = round(rect["y"] * frame.height / HEIGHT)
                right = round((rect["x"] + rect["width"]) * frame.width / WIDTH)
                bottom = round((rect["y"] + rect["height"]) * frame.height / HEIGHT)
                content = frame.crop((left, top, right, bottom)).convert("RGB")
                thumbnail = ImageOps.contain(content, REVIEW_TILE)
            draw.text((x + 5, y + 3), f"F{item.frames[0]} | {item.frames[0] / FPS:.3f} s", fill="white")
            sheet.paste(thumbnail, (x + (width - thumbnail.width) // 2, y + REVIEW_LABEL_HEIGHT))
        with TemporaryDirectory(dir=path.parent, prefix=".overview-") as folder:
            pending = Path(folder) / path.name
            sheet.save(pending, quality=88)
            pending.replace(path)

    def target(self, frames):
        return self._sample("target", list(frames))

    def _zoom_input(self, role, frames):
        video = self.core / f"{role}.mp4"
        expected = self.prepared["videos"][video.name]
        expect_hash(video, expected)
        rect = self.prepared["active_rect"]
        try:
            completed = subprocess.run(
                [str(PYTHON), "-B", str(ZOOM_DIAGNOSTIC), str(video),
                 "--frame-ids", *map(str, frames),
                 "--active-rect", *(str(rect[key]) for key in ("x", "y", "width", "height")),
                 "--canvas", str(WIDTH), str(HEIGHT)],
                check=True, capture_output=True, timeout=30,
            )
            measured = json.loads(completed.stdout)
        except (OSError, subprocess.SubprocessError, ValueError):
            return None
        if not isinstance(measured, dict) or measured.get("frame_ids") != frames:
            return None
        expect_hash(video, expected)
        return measured, expected

    def zoom_reference(self):
        """Measure optional reference guidance for an explicit camera zoom edit."""
        prompt = self.case["original_prompt_en"]
        count = self.timeline_frames
        if (self.case["category_key"] != "Te_Camera_trajectory_change" or count < 5
                or not ZOOM_COMMAND.search(prompt) or ZOOM_NEGATION.search(prompt)):
            return None
        frames = [round((count - 1) * part / 4) for part in range(5)]
        target = self._zoom_input("target", frames)
        if target is None:
            return None
        measured, target_sha256 = target
        result = {
            "frame_ids": frames,
            "fps": FPS,
            "target_scale_track": [round(value, 4) for value in measured["scale_track"]],
            "target_center_shift_xy": [
                [round(x, 4), round(y, 4)] for x, y in measured["center_shift_xy"]
            ],
            "target_sha256": target_sha256,
            "confidence": measured["confidence"],
        }
        native_source = self.case.get("native_video_probe") or {}
        native_target = self.case.get("target_native_video_probe") or {}
        sw, sh = native_source.get("width"), native_source.get("height")
        tw, th = native_target.get("width"), native_target.get("height")
        same_aspect = (all(type(value) is int and value > 0 for value in (sw, sh, tw, th))
                       and sw * th == tw * sh)
        if same_aspect and frames[-1] < self.case["original_frame_count"]:
            source = self._zoom_input("source", frames)
            if source is not None:
                measured_source, source_sha256 = source
                result["source_scale_track"] = [
                    round(value, 4) for value in measured_source["scale_track"]
                ]
                result["source_sha256"] = source_sha256
        return result

    def validate_plan(self, observed_target_frames):
        if self.plan.is_symlink() or not self.plan.is_file():
            raise ValueError("Write a regular edit_plan.json at the scene root")
        plan = read_json(self.plan)
        if not isinstance(plan, dict):
            raise ValueError("The edit plan must be a JSON object")
        count = self.timeline_frames
        objects = self._validate_scope(plan)
        checks = alignment_checks(plan, count, max_frames=MAX_ALIGNMENT_FRAMES)
        required = required_kinds(self.case) | quality.required(self.case)
        missing = required - {check["kind"] for check in checks.values()}
        if missing:
            raise ValueError(f"Missing alignment checks for {', '.join(sorted(missing))}")
        quality.validate_checks(checks, count - 1, required,
                                instruction=self.case["original_prompt_en"])
        planned = sorted({frame for check in checks.values() for frame in check["frames"]})
        event_frames = {event["id"]: round(event["time"] * FPS) for event in plan["events"]}
        if any(not 0 <= frame < count for frame in event_frames.values()):
            raise ValueError(f"Every event must use a valid {self.timeline_label} frame time before tail padding")
        unseen = (set(planned) | set(event_frames.values())) - set(observed_target_frames)
        if unseen:
            raise ValueError(f"View these event or check {self.timeline_label} frames before submitting: {sorted(unseen)}")
        critical_events = {}
        for event in plan["events"]:
            event_id = event["id"]
            if "acceptance_check" not in event:
                raise ValueError(f"Set acceptance_check to a check ID or null for event {event_id}")
            check_id = event["acceptance_check"]
            if check_id is None:
                continue
            frame = event_frames[event_id]
            if not isinstance(check_id, str) or check_id not in checks or frame not in checks[check_id]["frames"]:
                raise ValueError(f"Event {event_id} at frame {frame} needs an acceptance_check that includes that frame")
            critical_events[event_id] = {"frame": frame, "check": check_id}
        if not critical_events:
            raise ValueError("Identify at least one edit-defining event with its acceptance_check")
        placements = _person_placements(plan, objects, planned)
        details = _review_detail_regions(plan, checks, placements, critical_events,
                                         self.prepared["active_rect"], self.case)
        receipt = self.evidence / "plan.json"
        data = dict(plan_sha256=digest(self.plan), alignment_sha256=alignment_digest(plan),
                    frames=planned, event_frames=event_frames, critical_events=critical_events)
        if placements:
            data["person_placement"] = placements
        if details:
            data["review_detail"] = details
        if receipt.exists() and read_json(receipt) != data:
            raise ValueError("The accepted edit plan has changed")
        if not receipt.exists():
            write_json(receipt, data)
        return plan

    def _frozen_plan(self):
        receipt = read_json(self.evidence / "plan.json")
        if self.plan.is_symlink():
            raise ValueError("The frozen edit plan must remain a regular file")
        expect_hash(self.plan, receipt["plan_sha256"])
        return receipt

    def _scene_files(self):
        for name, expected in self.prepared["fixed"].items():
            expect_hash(self.scene / name, expected)
        case = self.scene / "case"
        if case.is_symlink() or not case.is_dir():
            raise ValueError("The authored case must be a real directory")
        files = {}
        for path in sorted(case.rglob("*")):
            if path.is_symlink():
                raise ValueError(f"Unexpected symlink in authored case: {path.name}")
            if path.is_dir():
                continue
            if not path.is_file() or path.suffix.lower() not in PROCEDURAL:
                raise ValueError(f"Use only procedural scene files: {path.name}")
            files[path.relative_to(self.scene).as_posix()] = digest(path)
        if not {"case/index.html", "case/main.js"} <= files.keys():
            raise ValueError("The scene needs case/index.html and case/main.js")
        check_scene_files(self.scene)
        return files

    def _target_sheet(self, frames, path):
        images = self.target(frames)
        width, height = REVIEW_TILE
        sheet = Image.new("RGB", (width * len(images), height + REVIEW_LABEL_HEIGHT), "white")
        draw = ImageDraw.Draw(sheet)
        for column, item in enumerate(images):
            with Image.open(item.path) as image:
                thumb = ImageOps.contain(image.convert("RGB"), REVIEW_TILE)
            x = column * width
            sheet.paste(thumb, (x + (width - thumb.width) // 2, REVIEW_LABEL_HEIGHT))
            draw.text((x + 5, 4), f"{item.frames[0] / FPS:.3f} s", fill="black")
        sheet.save(path, quality=88)

    def person_targets(self, plan):
        if not quality.detailed_action(self.case):
            return []
        poses = plan.get("person_placement")
        if not poses:
            return []
        path = self.evidence / "observations/target-person-detail.png"
        path.parent.mkdir(exist_ok=True)
        frames = self._person_detail(poses, path)
        return [EvidenceImage.from_file(path, "target_person_detail", frames)]

    def _person_detail(self, placements, destination):
        by_frame = _person_detail_boxes(placements)
        rect = self.prepared["active_rect"]
        active = (rect["x"], rect["y"], rect["x"] + rect["width"], rect["y"] + rect["height"])
        times = sorted(by_frame)
        if len(times) > MAX_REVIEW_DETAILS:
            times = [times[0], times[len(times) // 2], times[-1]]
        if not times:
            return ()
        tiles = (320, 194)
        cell_height = tiles[1] + REVIEW_LABEL_HEIGHT
        target = self.core / "target.mp4"
        expect_hash(target, self.prepared["videos"][target.name])
        pixels = _decode_detail_frames(target, times)
        sheet = Image.new("RGB", (len(times) * tiles[0], cell_height), "#142833")
        draw = ImageDraw.Draw(sheet)
        for column, frame in enumerate(times):
            left, top, right, bottom = by_frame[frame]
            box = _clip_detail_box((int(left), int(top), round(right), round(bottom)), active)
            if box[0] >= box[2] or box[1] >= box[3]:
                box = active
            detail = ImageOps.contain(pixels[frame].crop(box), tiles)
            x = column * tiles[0]
            draw.text((x + 5, 3), f"TARGET DETAIL | F{frame}", fill="white")
            sheet.paste(detail, (x + (tiles[0] - detail.width) // 2, REVIEW_LABEL_HEIGHT))
        with TemporaryDirectory(dir=destination.parent) as temp:
            pending = Path(temp) / destination.name
            sheet.save(pending)
            pending.replace(destination)
        return times

    def _write_review_details(self, directory, regions):
        if not regions:
            return []
        target = self.core / "target.mp4"
        expect_hash(target, self.prepared["videos"][target.name])
        frames = [region["frame"] for region in regions]
        target_pixels = _decode_detail_frames(target, frames)
        candidate_pixels = _decode_detail_frames(directory / "candidate.mp4", frames)
        details = []
        for region in regions:
            frame, box = region["frame"], region["box"]
            path = _detail_path(directory, frame)
            _write_detail_pair(target_pixels[frame], candidate_pixels[frame], path, frame, box)
            details.append({**region, "sha256": digest(path)})
        return details

    def _review_images(self, directory, receipt):
        verified_render_sheets(directory, receipt)
        images = [paired_review_image(directory, receipt)]
        if "person_detail_sha256" in receipt:
            path = directory / PERSON_DETAIL_SHEET
            expect_hash(path, receipt["person_detail_sha256"])
            images.append(EvidenceImage(path, "paired_person_detail", tuple(receipt["person_detail_frames"]),
                                        receipt["person_detail_sha256"]))
        for region in receipt.get("review_detail", []):
            path = _detail_path(directory, region["frame"])
            expect_hash(path, region["sha256"])
            images.append(EvidenceImage(path, REVIEW_DETAIL_ROLE, (region["frame"],), region["sha256"]))
        return images

    def existing_review_images(self, label):
        """Reopen published comparison evidence without consulting the current scene revision."""
        directory = self._evidence_directory(label)
        receipt = read_json(directory / "receipt.json")
        if receipt["mode"] == "video":
            expect_hash(directory / "candidate.mp4", receipt["video_sha256"])
        return self._review_images(directory, receipt)

    def _evidence_directory(self, label):
        if not label or not label.isascii() or not label.replace("-", "").replace("_", "").isalnum():
            raise ValueError("The evidence label must be an ASCII name or number")
        return self.evidence / label

    def _complete_review_evidence(self, directory, receipt, plan):
        frames = receipt["frames"]
        target = directory / "target.jpg"
        self._target_sheet(frames, target)
        receipt["target_sha256"] = digest(target)
        if receipt["mode"] == "video":
            details = self._write_review_details(directory, plan.get("review_detail", []))
            if details:
                receipt["review_detail"] = details
        paired = directory / PAIRED_REVIEW_SHEET
        _write_paired_review_sheet(target, directory / "candidate.png", paired, frames)
        receipt["paired_review_sha256"] = digest(paired)

    def _capture(self, label, mode, frames=None):
        directory = self._evidence_directory(label)
        plan = self._frozen_plan()
        files = self._scene_files()
        frames = plan["frames"] if frames is None else sorted(set(frames))
        if (not frames or any(type(frame) is not int for frame in frames)
                or not set(frames) <= set(plan["frames"])
                or (mode == "video" and frames != plan["frames"])):
            raise ValueError(f"Compare a nonempty selection of the frozen plan's {self.timeline_label} frames")
        identity = dict(mode=mode, appearance="color", frames=frames, scene_sha256=files,
                        plan_sha256=plan["plan_sha256"])
        if directory.exists():
            receipt = read_json(directory / "receipt.json")
            if any(receipt[key] != value for key, value in identity.items()):
                raise ValueError(f"Evidence label {label} already belongs to a different scene or frame selection")
            if mode == "video":
                expect_hash(directory / "candidate.mp4", receipt["video_sha256"])
            return self._review_images(directory, receipt)
        with TemporaryDirectory(dir=self.evidence, prefix=f".{label}-") as tmp:
            workspace = Path(tmp) / "scene"
            workspace.mkdir()
            for relative in (*files, *self.prepared["fixed"], "edit_plan.json"):
                if relative == "prompt.json":
                    continue
                dest = workspace / relative
                dest.parent.mkdir(exist_ok=True, parents=True)
                shutil.copyfile(self.scene / relative, dest)
                expect_hash(dest, (files | self.prepared["fixed"] | {"edit_plan.json": plan["plan_sha256"]})[relative])
            log = self.evidence / f"{label}.render.log"
            _render(workspace, mode, frames, log)
            if files != self._scene_files() or plan != self._frozen_plan():
                raise RenderError("Scene changed during trusted rendering")
            rendered = read_json(workspace / "preview-evidence.json")
            candidate = workspace / "preview.png"
            expect_hash(candidate, rendered["preview_sha256"])
            if (rendered["mode"] != mode or rendered["alignment_sha256"] != plan["alignment_sha256"]
                    or rendered["times_seconds"] != [frame / FPS for frame in frames]):
                raise RenderError("Renderer disclosed a different phase, plan or frame clock")
            pending = Path(tmp) / "evidence"
            pending.mkdir()
            candidate.replace(pending / "candidate.png")
            receipt = dict(identity, candidate_sha256=digest(pending / "candidate.png"))
            if mode == "preview":
                receipt["preview_chroma"] = _preview_chroma(pending / "candidate.png")
            else:
                final = workspace / "case/reconstruction.mp4"
                count = self.output_frames
                try:
                    check_video(final, frames=count)
                    chroma = measure_video_chroma(final, count, Path(shutil.which("ffmpeg")))
                except ValueError as error:
                    raise RenderError(f"Encoded video audit failed: {error}") from error
                scope = read_json(workspace / "scope-audit.json")
                objects = self._validate_scope(read_json(self.plan))
                counts = scope["max_visible_drawables"]
                if (scope["plan_sha256"] != plan["plan_sha256"] or scope["frames"] != count
                        or counts.keys() != objects.keys()
                        or any(type(n) is not int or n < 1 or (objects[k]["form"] == "solid" and n != 1)
                               for k, n in counts.items())):
                    raise RenderError("Final scope evidence does not match the frozen plan")
                final.replace(pending / "candidate.mp4")
                (workspace / "case/camera_trajectory.json").replace(pending / "camera_trajectory.json")
                receipt.update(video_sha256=digest(pending / "candidate.mp4"), chroma=chroma, scope=scope)
            self._complete_review_evidence(pending, receipt, plan)
            write_json(pending / "receipt.json", receipt)
            pending.rename(directory)
        return self._review_images(directory, receipt)

    def preview(self, label, frames=None):
        return self._capture(label, "preview", frames)

    def encode(self, label="encoded"):
        return self._capture(label, "video")

    def frozen_motion(self, label, plan):
        if "continuity" not in quality.required(self.case):
            return []
        dynamic = [check for check in plan["alignment_checks"]
                   if check["kind"] == "continuity" and check["target"].get("changes") is True]
        if not dynamic:
            return []
        directory = self._evidence_directory(label)
        receipt = read_json(directory / "receipt.json")
        candidate = directory / "candidate.png"
        expect_hash(candidate, receipt["candidate_sha256"])
        width, height = REVIEW_TILE
        last = self.timeline_frames - 1
        findings = []
        with Image.open(candidate) as sheet:
            for check in dynamic:
                frames = quality.continuity_frames(check["frames"], last)
                indexes = [receipt["frames"].index(frame) for frame in frames]
                panels = [sheet.crop((i * width, REVIEW_LABEL_HEIGHT, (i + 1) * width, REVIEW_LABEL_HEIGHT + height))
                          .convert("RGB") for i in indexes]
                changes = [max(sum(channel.histogram()[7:]) for channel in ImageChops.difference(panels[0], panel).split())
                           for panel in panels[1:]]
                if max(changes) < 8:
                    description = ("which the target plan identifies as changing retained action."
                                   if self.task_mode == "paired_target" else
                                   "which the edit plan identifies as changing retained action.")
                    action = "observed" if self.task_mode == "paired_target" else "planned"
                    findings.append({"id": check["id"], "passed": False, "frames": frames,
                                     "observation": f"The candidate is visually frozen across F{frames[0]}–F{frames[-1]}, "
                                                    + description,
                                     "fix": f"Continue the retained subjects' {action} pose and position changes through the final frame.",
                                     "source": "encoded_motion_audit"})
        return findings

    def luma_advisory(self, label):
        """Inspect trusted boundary frames for brightness shifts worth a visual recheck."""
        plan = self._frozen_plan()
        checks = [check for check in read_json(self.plan)["alignment_checks"]
                  if check["kind"] == "boundary"]
        if not checks:
            return None
        directory = self._evidence_directory(label)
        receipt = read_json(directory / "receipt.json")
        mode = receipt["mode"]
        frames = receipt["frames"]
        if (mode not in {"preview", "video"} or receipt["plan_sha256"] != plan["plan_sha256"]
                or any(type(frame) is not int for frame in frames)
                or frames != sorted(set(frames)) or not set(frames) <= set(plan["frames"])
                or (mode == "video" and frames != plan["frames"])):
            raise ValueError("Brightness evidence does not match the frozen plan and frame clock")
        boundary_ids = [check["id"] for check in checks if set(check["frames"]) <= set(frames)]
        if len(frames) < 3 or not boundary_ids:
            return None
        if receipt["scene_sha256"] != self._scene_files():
            raise ValueError("Brightness evidence belongs to another scene revision")
        target, candidate = verified_render_sheets(directory, receipt)
        if mode == "video":
            expect_hash(directory / "candidate.mp4", receipt["video_sha256"])
        advisory = brightness_leakage(
            target, candidate, frame_ids=frames, active_rect=self.prepared["active_rect"],
            canvas=(WIDTH, HEIGHT), tile=REVIEW_TILE, label_height=REVIEW_LABEL_HEIGHT,
        )
        if advisory is None:
            return None
        return dict(
            advisory, boundary_check_ids=boundary_ids,
            target_sheet_sha256=receipt["target_sha256"], candidate_sheet_sha256=receipt["candidate_sha256"],
        )

    def encoding_equivalence(self, preview_label, encoded_label):
        """Compare complete aligned preview and decoded-video sheets for the same frozen scene."""
        preview_dir = self._evidence_directory(preview_label)
        encoded_dir = self._evidence_directory(encoded_label)
        preview = read_json(preview_dir / "receipt.json")
        encoded = read_json(encoded_dir / "receipt.json")
        if preview.get("mode") != "preview" or encoded.get("mode") != "video":
            return {"equivalent": False, "reason": "expected_preview_and_video_receipts"}

        plan = self._frozen_plan()
        identity = {
            "appearance": "color",
            "scene_sha256": self._scene_files(),
            "plan_sha256": plan["plan_sha256"],
            "frames": plan["frames"],
            "target_sha256": encoded["target_sha256"],
        }
        if any(preview.get(key) != value or encoded.get(key) != value for key, value in identity.items()):
            return {"equivalent": False, "reason": "preview_and_video_evidence_differ"}

        for directory, receipt in ((preview_dir, preview), (encoded_dir, encoded)):
            verified_render_sheets(directory, receipt)
        expect_hash(encoded_dir / "candidate.mp4", encoded["video_sha256"])
        chroma = encoded.get("chroma") or {}
        delta = chroma.get("max_chroma_delta")
        if (chroma.get("frames_checked") != self.case["target_aligned_frame_count"]
                or type(delta) is not int or not 0 <= delta <= 128):
            return {"equivalent": False, "reason": "missing_full_video_chroma_audit"}

        metrics = _sheet_difference(
            preview_dir / "candidate.png", encoded_dir / "candidate.png", identity["frames"],
        )
        equivalent = (metrics["max_absolute_rgb"] <= REVIEW_MAX_RGB_DELTA
                      and all(frame["mean_absolute_rgb"] <= REVIEW_MEAN_RGB_DELTA
                              for frame in metrics["frames"]))
        proof = dict(
            identity, equivalent=equivalent, preview_sha256=preview["candidate_sha256"],
            encoded_sha256=encoded["candidate_sha256"], video_sha256=encoded["video_sha256"],
            chroma=chroma, metrics=metrics,
            thresholds={"max_absolute_rgb": REVIEW_MAX_RGB_DELTA,
                        "mean_absolute_rgb": REVIEW_MEAN_RGB_DELTA,
                        "mean_scope": "per_frame"},
        )
        if not equivalent:
            proof["reason"] = "encoded_pixels_exceed_threshold"
        return proof

    def accept(self, label="encoded"):
        """Return the audited encoded candidate after the controller accepts its review."""
        directory = self._evidence_directory(label)
        if not (directory / "receipt.json").is_file():
            raise ValueError("Accept an existing encoded review candidate")
        self.encode(label)
        receipt = read_json(directory / "receipt.json")
        final = directory / "candidate.mp4"
        expect_hash(final, receipt["video_sha256"])
        return final


def _scene_identity(settings):
    runtime = STAGE_RUNTIME.read_text(encoding="utf-8").replace(
        "/* @V3_SETTINGS@ */ null", json.dumps(settings, separators=(",", ":")),
    )
    geometry = {name: STAGE_RUNTIME.with_name(name).read_bytes() for name in GEOMETRY_MODULES}
    return dict(stage_runtime_sha256=hashlib.sha256(runtime.encode()).hexdigest(),
                geometry_sha256={name: hashlib.sha256(data).hexdigest()
                                 for name, data in geometry.items()}), runtime, geometry


def _write_scene_seed(scene, settings, case, runtime, geometry):
    scene.mkdir(exist_ok=True)
    (scene / "case").mkdir(exist_ok=True)
    (scene / "vendor").mkdir(exist_ok=True)
    write_json(scene / "settings.json", settings)
    write_json(scene / "prompt.json", {"prompt": case["original_prompt_en"]})
    shutil.copyfile(ENGINE / "templates/index.html", scene / "case/index.html")
    (scene / "case/main.js").write_text("// Add procedural scene here.\n", encoding="utf-8")
    for name in ("three.module.js", "LICENSE.threejs"):
        shutil.copyfile(ENGINE / "vendor" / name, scene / "vendor" / name)
    (scene / "vendor/stage_runtime.js").write_text(runtime, encoding="utf-8")
    for name, data in geometry.items():
        (scene / "vendor" / name).write_bytes(data)
    return {name: digest(scene / name) for name in (
        "settings.json", "prompt.json", "vendor/three.module.js", "vendor/LICENSE.threejs",
        "vendor/stage_runtime.js", *(f"vendor/{name}" for name in GEOMETRY_MODULES),
    )}


def _verify_staged_scene(media, identity):
    if any(media.prepared[key] != value for key, value in identity.items()):
        raise ValueError("Existing staged inputs belong to another frozen cohort")
    trusted = {"vendor/stage_runtime.js": identity["stage_runtime_sha256"],
               **{f"vendor/{name}": sha256 for name, sha256 in identity["geometry_sha256"].items()}}
    if any(media.prepared["fixed"].get(name) != sha256 for name, sha256 in trusted.items()):
        raise ValueError("Staged geometry modules differ from the trusted implementation")
    for name, sha256 in media.prepared["fixed"].items():
        expect_hash(media.scene / name, sha256)
    for name, sha256 in media.prepared["videos"].items():
        expect_hash(media.core / name, sha256)


def stage_target_aligned(row, workdir):
    """Prepare or reopen a target-aligned curation scene from a paired (source, target, prompt) dict."""
    from .inference_media import active_rectangle, has_full_color_range, normalize_source, probe_video

    source = Path(row["source_video"]).resolve()
    target = Path(row["target_video"]).resolve()
    if not source.is_file() or not target.is_file():
        raise FileNotFoundError(f"Missing source or target video: {source}, {target}")
    case_id = str(row["id"])
    category_key = str(row.get("category_key") or "Temporal")
    prompt = str(row["original_prompt_en"])
    workdir = Path(workdir).resolve()
    workdir.mkdir(parents=True, exist_ok=True)
    core = workdir / "inputs"
    scene = workdir / "scene"
    (workdir / "evidence").mkdir(exist_ok=True)
    base_inputs = {
        "id": case_id,
        "category_key": category_key,
        "original_prompt_en": prompt,
        "source_video": str(source),
        "source_sha256": digest(source),
        "target_video": str(target),
        "target_sha256": digest(target),
    }
    if core.exists():
        receipt = read_json(core / "prepared.json")
    else:
        with TemporaryDirectory(dir=workdir, prefix=".curation-stage-") as tmp:
            pending = Path(tmp) / "inputs"
            pending.mkdir()
            src_stream = probe_video(source)
            tgt_stream = probe_video(target)
            rect = active_rectangle(tgt_stream)
            src_out = pending / "source.mp4"
            tgt_out = pending / "target.mp4"
            normalize_source(source, src_out, rect, full_range=has_full_color_range(src_stream))
            normalize_source(target, tgt_out, rect, full_range=has_full_color_range(tgt_stream))
            src_frames = int(probe_video(src_out, count_frames=True)["nb_read_frames"])
            tgt_frames = int(probe_video(tgt_out, count_frames=True)["nb_read_frames"])
            if tgt_frames < 5:
                raise ValueError(f"Expected at least 5 frames in target video: {target}")
            aligned = 5 + 17 * ((tgt_frames - 5 + 16) // 17)
            check_video(src_out, frames=src_frames)
            check_video(tgt_out, frames=tgt_frames)
            src_cond = pending / "source_condition.mp4"
            tgt_cond = pending / "target_condition.mp4"
            if src_frames < aligned:
                normalize_source(src_out, src_cond, rect, padding=aligned - src_frames)
            else:
                src_cond.hardlink_to(src_out)
            if tgt_frames < aligned:
                normalize_source(tgt_out, tgt_cond, rect, padding=aligned - tgt_frames)
            else:
                tgt_cond.hardlink_to(tgt_out)
            settings = dict(
                width=WIDTH,
                height=HEIGHT,
                fps=FPS,
                frames=aligned,
                target_duration=tgt_frames / FPS,
                target_original_frame_count=tgt_frames,
                padding_frames=aligned - tgt_frames,
                active_rect=rect,
                audit_edit_objects=True,
                publish_preview_evidence=True,
                alignment_frame_limit=MAX_ALIGNMENT_FRAMES,
                audit_depth_of_field=True,
            )
            scene_identity, runtime, geometry = _scene_identity(settings)
            fixed = _write_scene_seed(scene, settings, base_inputs, runtime, geometry)
            videos = {
                "source.mp4": digest(src_out),
                "target.mp4": digest(tgt_out),
                "source_condition.mp4": digest(src_cond),
                "target_condition.mp4": digest(tgt_cond),
            }
            receipt = dict(
                base_inputs,
                active_rect=rect,
                original_frame_count=src_frames,
                target_original_frame_count=tgt_frames,
                target_aligned_frame_count=aligned,
                videos=videos,
                **scene_identity,
                fixed=fixed,
            )
            write_json(pending / "prepared.json", receipt)
            pending.rename(core)
    settings = dict(
        width=WIDTH,
        height=HEIGHT,
        fps=FPS,
        frames=receipt["target_aligned_frame_count"],
        target_duration=receipt["target_original_frame_count"] / FPS,
        target_original_frame_count=receipt["target_original_frame_count"],
        padding_frames=receipt["target_aligned_frame_count"] - receipt["target_original_frame_count"],
        active_rect=receipt["active_rect"],
        audit_edit_objects=True,
        publish_preview_evidence=True,
        alignment_frame_limit=MAX_ALIGNMENT_FRAMES,
        audit_depth_of_field=True,
    )
    scene_identity, _, _ = _scene_identity(settings)
    case = dict(
        base_inputs,
        original_frame_count=receipt["original_frame_count"],
        target_original_frame_count=receipt["target_original_frame_count"],
        target_aligned_frame_count=receipt["target_aligned_frame_count"],
        source_condition_video=str(core / "source_condition.mp4"),
        target_condition_video=str(core / "target_condition.mp4"),
    )
    media = MediaCase(workdir, case)
    _verify_staged_scene(media, dict(base_inputs, **scene_identity))
    return media
