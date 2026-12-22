"""Source conditioning normalization, ComfyUI execution client, and final video export."""

from __future__ import annotations

from fractions import Fraction
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
from typing import Any

import requests

from ..engine.video import FPS, HEIGHT, WIDTH

MAX_FRAMES_H3 = 243  # 5 + 17 * 14 (10.125s at 24 fps)


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def probe_video_stream(path: str | Path) -> dict:
    out = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-threads",
            "1",
            "-count_frames",
            "-show_streams",
            "-show_format",
            "-of",
            "json",
            str(path),
        ],
        timeout=90,
    )
    data = json.loads(out)
    v = next(s for s in data["streams"] if s["codec_type"] == "video")
    has_audio = any(s["codec_type"] == "audio" for s in data["streams"])
    dur = float(data["format"].get("duration") or v.get("duration") or 0.0)
    rotation = next((sd["rotation"] for sd in v.get("side_data_list", []) if "rotation" in sd), 0)
    return {
        "width": int(v["width"]),
        "height": int(v["height"]),
        "sample_aspect_ratio": v.get("sample_aspect_ratio", "1:1"),
        "rotation": rotation,
        "nb_frames": int(v.get("nb_read_frames") or v.get("nb_frames") or 0),
        "duration": dur,
        "pix_fmt": v.get("pix_fmt"),
        "color_range": v.get("color_range"),
        "has_audio": has_audio,
    }


def compute_active_rect(info: dict, *, width: int = WIDTH, height: int = HEIGHT) -> dict:
    w, h = int(info["width"]), int(info["height"])
    sar = info.get("sample_aspect_ratio", "1:1")
    aspect = Fraction(w, h)
    if sar not in (None, "N/A", "0:1", "1:1"):
        aspect *= Fraction(sar.replace(":", "/"))
    if int(info.get("rotation", 0)) % 180 == 90:
        aspect = 1 / aspect
    if aspect >= Fraction(width, height):
        rw, rh = width, max(2, int(width / aspect) // 2 * 2)
    else:
        rw, rh = max(2, int(height * aspect) // 2 * 2), height
    return {
        "x": (width - rw) // 4 * 2,
        "y": (height - rh) // 4 * 2,
        "width": rw,
        "height": rh,
    }


def aligned_h3_frame_count(visible_frames: int) -> int:
    """Round frame count up to MiniMax-H3's required ``17n + 5`` cadence."""
    if visible_frames < 5:
        raise ValueError(f"Video must contain at least 5 frames, got {visible_frames}")
    return 5 + 17 * ((visible_frames - 5 + 16) // 17)


def prepare_source_condition(
    raw_source: str | Path,
    dest_dir: str | Path,
    *,
    max_frames: int = MAX_FRAMES_H3,
) -> dict:
    """Normalize an arbitrary source MP4 into 960x544 24fps ``17n+5`` H3 condition input."""
    raw_source = Path(raw_source).resolve(strict=True)
    raw_sha = sha256_file(raw_source)
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)

    meta_path = dest_dir / f"{raw_sha}.json"
    vis_path = dest_dir / f"{raw_sha}_vis.mp4"
    cond_path = dest_dir / f"{raw_sha}_cond.mp4"
    if meta_path.is_file() and vis_path.is_file() and cond_path.is_file():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if meta.get("raw_sha256") == raw_sha and meta.get("condition_sha256"):
            return meta

    info = probe_video_stream(raw_source)
    rect = compute_active_rect(info)
    dur = info["duration"]
    full_range = info.get("color_range") == "pc" or str(info.get("pix_fmt", "")).startswith("yuvj")
    color = ":in_range=pc:out_range=tv" if full_range else ""
    range_args = ["-color_range", "tv"] if full_range else []

    if dur > max_frames / FPS:
        speed = dur / (max_frames / FPS)
        time_vf = f"setpts=(PTS-STARTPTS)/{speed:.8f},fps={FPS}"
        max_frames_args = ["-frames:v", str(max_frames)]
        time_compressed = True
    else:
        time_vf = f"setpts=PTS-STARTPTS,fps={FPS}"
        max_frames_args = []
        time_compressed = False

    vis_vf = f"{time_vf},scale={rect['width']}:{rect['height']}{color},setsar=1"
    fd, tmp_vis = tempfile.mkstemp(prefix=f".{raw_sha}_vis.", suffix=".mp4", dir=str(dest_dir))
    os.close(fd)
    try:
        subprocess.run(
            [
                "ffmpeg", "-y", "-v", "error", "-nostdin", "-threads", "1",
                "-i", str(raw_source), "-map", "0:v:0",
                "-vf", vis_vf, "-filter_threads", "1", *max_frames_args,
                "-an", "-sn", "-dn",
                "-c:v", "libx264", "-threads:v", "2", "-crf", "18", "-preset", "fast",
                "-pix_fmt", "yuv420p", *range_args, "-movflags", "+faststart",
                tmp_vis,
            ],
            check=True,
            capture_output=True,
            timeout=240,
        )
        vinfo = probe_video_stream(tmp_vis)
        vis_frames = min(vinfo["nb_frames"], max_frames)
        os.replace(tmp_vis, vis_path)
    except BaseException:
        Path(tmp_vis).unlink(missing_ok=True)
        raise

    aligned = aligned_h3_frame_count(vis_frames)
    pad = aligned - vis_frames
    cond_vf = f"pad={WIDTH}:{HEIGHT}:{rect['x']}:{rect['y']}:black,setsar=1"
    if pad > 0:
        cond_vf += f",tpad=stop_mode=clone:stop={pad}"

    fd, tmp_cond = tempfile.mkstemp(prefix=f".{raw_sha}_cond.", suffix=".mp4", dir=str(dest_dir))
    os.close(fd)
    keep_audio = bool(info["has_audio"] and not time_compressed)
    try:
        if keep_audio:
            cmd = [
                "ffmpeg", "-y", "-v", "error", "-nostdin", "-threads", "1",
                "-i", str(vis_path), "-i", str(raw_source),
                "-map", "0:v:0", "-map", "1:a:0?",
                "-vf", cond_vf, "-filter_threads", "1",
                "-af", "apad", "-shortest",
                "-c:a", "aac", "-b:a", "192k", "-sn", "-dn",
                "-c:v", "libx264", "-threads:v", "2", "-crf", "18", "-preset", "fast",
                "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                tmp_cond,
            ]
        else:
            cmd = [
                "ffmpeg", "-y", "-v", "error", "-nostdin", "-threads", "1",
                "-i", str(vis_path), "-map", "0:v:0",
                "-vf", cond_vf, "-filter_threads", "1",
                "-an", "-sn", "-dn",
                "-c:v", "libx264", "-threads:v", "2", "-crf", "18", "-preset", "fast",
                "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                tmp_cond,
            ]
        subprocess.run(cmd, check=True, capture_output=True, timeout=240)
        cond_info = probe_video_stream(tmp_cond)
        os.replace(tmp_cond, cond_path)
    except BaseException:
        Path(tmp_cond).unlink(missing_ok=True)
        raise

    meta = {
        "raw_source_video": str(raw_source),
        "raw_sha256": raw_sha,
        "raw_width": info["width"],
        "raw_height": info["height"],
        "raw_duration": dur,
        "raw_has_audio": info["has_audio"],
        "condition_has_audio": cond_info["has_audio"],
        "time_compressed": time_compressed,
        "active_rect": rect,
        "source_video": str(vis_path),
        "source_sha256": sha256_file(vis_path),
        "condition_path": str(cond_path),
        "condition_sha256": sha256_file(cond_path),
        "original_frame_count": vis_frames,
        "aligned_frame_count": aligned,
        "padded_frames": pad,
        "fps": FPS,
        "width": WIDTH,
        "height": HEIGHT,
    }
    meta_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    return meta


def export_edited_video(
    raw_mp4: str | Path,
    dest_mp4: str | Path,
    *,
    visible_frames: int,
    active_rect: dict | None = None,
    raw_duration: float | None = None,
    time_compressed: bool = False,
    preserve_audio: bool = True,
    fps: int = FPS,
) -> dict:
    """Trim alignment padding frames and crop ``active_rect`` from raw ComfyUI output."""
    dest_mp4 = Path(dest_mp4)
    dest_mp4.parent.mkdir(parents=True, exist_ok=True)
    pts_expr = f"N/({fps}*TB)"
    if time_compressed and raw_duration and raw_duration > visible_frames / fps:
        out_fps = visible_frames / raw_duration
        pts_expr = f"N/({out_fps:.6f}*TB)"

    filters = [f"select='lt(n,{visible_frames})'", f"setpts={pts_expr}"]
    if active_rect:
        filters.append(
            f"crop={active_rect['width']}:{active_rect['height']}:{active_rect['x']}:{active_rect['y']}"
        )
    filters.append("setsar=1")
    vf = ",".join(filters)

    raw_info = probe_video_stream(raw_mp4)
    audio_args = (
        ["-map", "0:a:0?", "-c:a", "aac", "-b:a", "192k", "-shortest"]
        if (preserve_audio and raw_info["has_audio"] and not time_compressed)
        else ["-an"]
    )

    fd, tmp_mp4 = tempfile.mkstemp(prefix=f".{dest_mp4.stem}.", suffix=".mp4.tmp", dir=str(dest_mp4.parent))
    os.close(fd)
    try:
        subprocess.run(
            [
                "ffmpeg", "-y", "-v", "error", "-nostdin", "-threads", "2",
                "-i", str(raw_mp4), "-map", "0:v:0",
                "-vf", vf, "-frames:v", str(visible_frames), "-fps_mode", "vfr",
                *audio_args, "-sn", "-dn",
                "-c:v", "libx264", "-threads:v", "4", "-crf", "16", "-preset", "medium",
                "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                "-f", "mp4", tmp_mp4,
            ],
            check=True,
            capture_output=True,
            timeout=240,
        )
        info = probe_video_stream(tmp_mp4)
        os.replace(tmp_mp4, dest_mp4)
        return info
    except BaseException:
        Path(tmp_mp4).unlink(missing_ok=True)
        raise


class ComfyUIClient:
    """Minimal HTTP/local client for submitting ProxyEditor graphs to a running ComfyUI server."""

    def __init__(
        self,
        server_url: str = "http://127.0.0.1:8188",
        *,
        comfy_input_dir: str | Path | None = None,
        comfy_output_dir: str | Path | None = None,
    ):
        self.server_url = server_url.rstrip("/")
        self.comfy_input_dir = Path(comfy_input_dir) if comfy_input_dir else None
        self.comfy_output_dir = Path(comfy_output_dir) if comfy_output_dir else None

    def stage_input(self, local_path: str | Path) -> str:
        """Upload or hardlink an input video/image to ComfyUI and return its server-side filename."""
        src = Path(local_path).resolve(strict=True)
        digest = sha256_file(src)
        name = f"{digest}{src.suffix.lower()}"
        if self.comfy_input_dir is not None:
            self.comfy_input_dir.mkdir(parents=True, exist_ok=True)
            dst = self.comfy_input_dir / name
            if not dst.is_file():
                try:
                    os.link(src, dst)
                except OSError:
                    shutil.copyfile(src, dst)
            return name

        with src.open("rb") as fh:
            resp = requests.post(
                f"{self.server_url}/upload/image",
                files={"image": (name, fh)},
                data={"type": "input", "overwrite": "true"},
                timeout=120,
            )
        resp.raise_for_status()
        payload = resp.json()
        return payload.get("name", name)

    def run_workflow(
        self,
        graph: dict[str, Any],
        output_path: str | Path,
        *,
        timeout: int = 2400,
        poll_interval: float = 2.0,
    ) -> Path:
        """Queue a workflow, wait for completion, and save the rendered raw MP4 to ``output_path``."""
        resp = requests.post(f"{self.server_url}/prompt", json={"prompt": graph}, timeout=30)
        resp.raise_for_status()
        prompt_id = resp.json()["prompt_id"]

        deadline = time.monotonic() + timeout
        history = None
        while time.monotonic() < deadline:
            r = requests.get(f"{self.server_url}/history/{prompt_id}", timeout=20)
            r.raise_for_status()
            item = r.json().get(prompt_id)
            if item:
                status = item.get("status", {})
                if status.get("completed") and status.get("status_str") == "success":
                    history = item
                    break
                if status.get("status_str") == "error":
                    raise RuntimeError(f"ComfyUI execution failed for {prompt_id}: {status}")
            time.sleep(poll_interval)
        if history is None:
            raise TimeoutError(f"ComfyUI execution timed out after {timeout}s ({prompt_id})")

        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        # Locate the saved MP4 entry from SaveVideo node outputs
        file_meta = None
        for node_out in history.get("outputs", {}).values():
            for bucket in ("videos", "gifs", "images"):
                for entry in node_out.get(bucket, []):
                    if str(entry.get("filename", "")).endswith(".mp4"):
                        file_meta = entry
                        break
                if file_meta:
                    break
            if file_meta:
                break
        if not file_meta:
            raise RuntimeError(f"No MP4 artifact found in ComfyUI outputs for {prompt_id}")

        filename = file_meta["filename"]
        subfolder = file_meta.get("subfolder", "")
        if self.comfy_output_dir is not None:
            local_file = (self.comfy_output_dir / subfolder / filename) if subfolder else (self.comfy_output_dir / filename)
            if local_file.is_file():
                shutil.copyfile(local_file, output_path)
                return output_path

        dl = requests.get(
            f"{self.server_url}/view",
            params={"filename": filename, "subfolder": subfolder, "type": file_meta.get("type", "output")},
            timeout=180,
        )
        dl.raise_for_status()
        output_path.write_bytes(dl.content)
        return output_path
