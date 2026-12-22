"""Deterministic canvas rendering and a time-indexed visual review sheet."""
import argparse
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import math
import mimetypes
from pathlib import Path
import secrets
import subprocess
import threading
from urllib.parse import unquote, urlsplit

from PIL import Image, ImageDraw, ImageOps
from playwright.sync_api import TimeoutError as PlaywrightTimeout
from playwright.sync_api import sync_playwright


def contact_sheet(frames, times, output):
    sheet = Image.new("RGB", (320 * len(frames), 202), "white")
    draw = ImageDraw.Draw(sheet)
    for i, (raw, t) in enumerate(zip(frames, times)):
        with Image.open(io.BytesIO(raw)) as frame:
            thumbnail = ImageOps.contain(frame.convert("RGB"), (320, 180))
        x = 320 * i + (320 - thumbnail.width) // 2
        sheet.paste(thumbnail, (x, 22))
        draw.text((320 * i + 5, 4), f"{t:.3f} s", fill="black")
    sheet.save(output)


def publish_preview_evidence(scene, mode, times, alignment_sha256):
    path = scene / "preview-evidence.json"
    temporary = path.with_suffix(".tmp")
    sheet = (scene / "preview.png").read_bytes()
    evidence = dict(mode=mode, times_seconds=times, preview_sha256=hashlib.sha256(sheet).hexdigest())
    if alignment_sha256 is not None:
        evidence["alignment_sha256"] = alignment_sha256
    temporary.write_text(json.dumps(evidence) + "\n")
    temporary.replace(path)


def render(scene, mode, requested_times=None):
    scene = scene.resolve()
    settings = json.loads((scene / "settings.json").read_text())
    w, h, fps, count = (settings[k] for k in ("width", "height", "fps", "frames"))
    if any(not isinstance(v, int) or isinstance(v, bool) or v <= 0 for v in (w, h, fps, count)):
        raise ValueError("Rendering settings must be positive integers.")
    evidence = settings.get("publish_preview_evidence")
    scope = None
    if settings.get("audit_edit_objects"):
        if __package__:
            from . import scene_scope as scope
        else:
            import scene_scope as scope
        plan_bytes = (scene / "edit_plan.json").read_bytes()
        plan = json.loads(plan_bytes)
        objects = scope.validate_plan(
            plan, settings["target_duration"],
            allow_empty_objects=settings.get("allow_empty_audio_scope") is True,
        )
    target_count = settings.get("target_original_frame_count")
    alignment_sha256 = None
    if target_count is not None:
        if scope is None or type(target_count) is not int or not 0 < target_count <= count:
            raise ValueError("Invalid target frame count for the alignment review.")
        if __package__:
            from .alignment import MAX_REVIEW_FRAMES, alignment_digest, alignment_frames
        else:
            from alignment import MAX_REVIEW_FRAMES, alignment_digest, alignment_frames
        max_frames = settings.get("alignment_frame_limit", MAX_REVIEW_FRAMES)
        if type(max_frames) is not int or not MAX_REVIEW_FRAMES <= max_frames <= 6:
            raise ValueError("Invalid alignment frame limit.")
        indices = alignment_frames(plan, target_count, max_frames=max_frames)
        alignment_sha256 = alignment_digest(plan)
    else:
        indices = sorted({round((count - 1) * f) for f in (0, .25, .5, .75, 1)})
    times = requested_times if requested_times is not None else [i / fps for i in indices]
    if not times or any(not 0 <= t <= (count - 1) / fps for t in times):
        raise ValueError("Preview times must lie within the video.")
    if evidence:
        # Compare the white-model frame and the decoded target on the same output frame clock.
        times = list(dict.fromkeys(round(t * fps) / fps for t in times))
    token = secrets.token_urlsafe(24)
    suffixes = {".html", ".js", ".mjs", ".css", ".json", ".glsl", ".wgsl"}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            name = unquote(urlsplit(self.path).path).lstrip("/") or "case/index.html"
            path = (scene / name).resolve()
            allowed = any(path.is_relative_to(scene / directory) for directory in ("case", "vendor"))
            if (self.headers.get("X-Render-Token") != token or not allowed
                    or path.suffix not in suffixes):
                self.send_error(403)
                return
            if not path.is_file() or not path.resolve().is_relative_to(scene):
                self.send_error(404)
                return
            body = path.read_bytes()
            self.send_response(200)
            content_type = "text/javascript" if path.suffix in {".js", ".mjs"} else mimetypes.guess_type(name)[0]
            self.send_header("Content-Type", content_type or "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    temporary = scene / "case/reconstruction.partial.mp4"
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(args=[
                "--disable-dev-shm-usage", "--use-gl=angle",
                "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
            page = browser.new_page(viewport={"width": w, "height": h},
                                    device_scale_factor=1,
                                    extra_http_headers={"X-Render-Token": token})
            origin = f"http://127.0.0.1:{server.server_port}"
            page.route("**/*", lambda route: route.continue_()
                       if route.request.url.startswith(origin + "/") else route.abort())
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(origin + "/case/index.html", wait_until="networkidle")
            if errors:
                raise RuntimeError("; ".join(errors))
            try:
                page.wait_for_function(
                    "() => typeof window.reconstruction?.seek === 'function' && "
                    "typeof window.reconstruction?.pause === 'function'")
            except PlaywrightTimeout as error:
                if errors:
                    raise RuntimeError("; ".join(errors)) from error
                raise ValueError("Scene module did not register window.reconstruction. "
                                 "Call install() during module evaluation.") from error
            page.evaluate("window.reconstruction.pause()")
            canvas = page.locator("canvas")
            if canvas.count() != 1:
                raise ValueError("The scene must have exactly one canvas.")
            if scope:
                scope.observe(page, objects, depth_of_field=settings.get("audit_depth_of_field") is True)

            def capture(t):
                page.evaluate("async t => {await window.reconstruction.seek(t);}", t)
                if errors:
                    raise RuntimeError("; ".join(errors))
                raw = canvas.screenshot()
                with Image.open(io.BytesIO(raw)) as image:
                    if image.size != (w, h):
                        raise ValueError("Canvas size differs from the render contract.")
                return raw

            first = capture(0)
            capture((count - 1) / fps)
            if capture(0) != first:
                raise ValueError("seek() is not deterministic when called out of order.")
            if mode == "preview":
                contact_sheet([capture(t) for t in times], times, scene / "preview.png")
                if scope:
                    scope.inspect(page, final=False)
                if evidence:
                    publish_preview_evidence(scene, mode, times, alignment_sha256)
                return
            if not page.evaluate("typeof window.reconstruction.getCameraState === 'function'"):
                raise ValueError("Camera trajectory export requires getCameraState().")
            trajectory = []
            proc = subprocess.Popen([
                "ffmpeg", "-v", "error", "-y", "-f", "image2pipe", "-vcodec", "png",
                "-framerate", str(fps), "-i", "pipe:0", "-an", "-c:v", "libx264",
                "-pix_fmt", "yuv420p", "-threads", "1", str(temporary)],
                stdin=subprocess.PIPE)
            try:
                for i in range(count):
                    proc.stdin.write(capture(i / fps))
                    state = page.evaluate("window.reconstruction.getCameraState()")
                    for key, length in (("position", 3), ("quaternion", 4)):
                        values = state.get(key)
                        if (not isinstance(values, list) or len(values) != length
                                or any(isinstance(v, bool) or not isinstance(v, (int, float))
                                       or not math.isfinite(v) for v in values)):
                            raise ValueError(f"Invalid camera {key} at frame {i}.")
                    fov = state.get("fov")
                    if isinstance(fov, bool) or not isinstance(fov, (int, float)) or not 0 < fov < 180:
                        raise ValueError(f"Invalid camera FOV at frame {i}.")
                    record = {"frame": i, "time": i / fps, "position": state["position"],
                              "quaternion": state["quaternion"], "fov": fov}
                    if "focusDepth" in state or "apertureRadius" in state:
                        for key in ("focusDepth", "apertureRadius"):
                            value = state.get(key)
                            if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
                                raise ValueError(f"Invalid camera {key} at frame {i}.")
                            record[key] = value
                    if "shutterFraction" in state:
                        shutter = state["shutterFraction"]
                        if type(shutter) not in (int, float) or not 0 < shutter <= 1:
                            raise ValueError(f"Invalid camera shutterFraction at frame {i}.")
                        record["shutterFraction"] = shutter
                    trajectory.append(record)
                proc.stdin.close()
                if proc.wait() != 0:
                    raise RuntimeError("FFmpeg failed to encode the proxy.")
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    if proc.stdin and not proc.stdin.closed:
                        try:
                            proc.stdin.close()
                        except BrokenPipeError:
                            pass
                    try:
                        proc.wait(timeout=8)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()
            if scope:
                object_counts = scope.inspect(page, final=True)
            camera = dict(width=w, height=h, fps=fps, frames=count, trajectory=trajectory)
            camera_bytes = json.dumps(camera, indent=2).encode()
            anchor_camera = scene / "anchor/case/camera_trajectory.json"
            if anchor_camera.exists():
                expected = json.loads(anchor_camera.read_text())
                if {key: expected[key] for key in camera} != camera:
                    raise ValueError("The variant changed the anchor camera trajectory.")
                camera_bytes = anchor_camera.read_bytes()
            (scene / "case/camera_trajectory.json").write_bytes(camera_bytes)
            temporary.replace(scene / "case/reconstruction.mp4")
            browser.close()
        encoded = []
        for index in indices:
            encoded.append(subprocess.check_output([
                "ffmpeg", "-v", "error", "-i", str(scene / "case/reconstruction.mp4"),
                "-vf", f"select=eq(n\\,{index})", "-frames:v", "1",
                "-fps_mode", "passthrough", "-f", "image2pipe", "-vcodec", "png", "-"]))
        encoded_times = [i / fps for i in indices]
        contact_sheet(encoded, encoded_times, scene / "preview.png")
        if scope:
            scope.save_report(scene, plan_bytes, object_counts, count)
        if evidence:
            publish_preview_evidence(scene, mode, encoded_times, alignment_sha256)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
        temporary.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("preview", "video"))
    parser.add_argument("--scene", type=Path, default=Path.cwd())
    parser.add_argument("--times", help="Comma-separated preview timestamps")
    args = parser.parse_args()
    render(args.scene, args.mode,
           [float(t) for t in args.times.split(",")] if args.times else None)
