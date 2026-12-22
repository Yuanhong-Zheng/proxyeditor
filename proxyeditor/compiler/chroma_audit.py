"""Deterministic chroma and scene-directory hygiene audits."""

from pathlib import Path
import subprocess


def measure_video_chroma(video: Path, frames: int, ffmpeg: Path) -> dict:
    data = subprocess.check_output(
        [
            str(ffmpeg),
            "-v",
            "error",
            "-nostdin",
            "-threads",
            "1",
            "-i",
            str(video),
            "-map",
            "0:v:0",
            "-filter_threads",
            "1",
            "-vf",
            "signalstats,metadata=mode=print:file=-",
            "-f",
            "null",
            "-",
        ],
        text=True,
    )
    stats = {"UMIN": [], "UMAX": [], "VMIN": [], "VMAX": []}
    prefix = "lavfi.signalstats."
    for line in data.splitlines():
        key, _, value = line.partition("=")
        field = key.removeprefix(prefix)
        if key.startswith(prefix) and field in stats:
            stats[field].append(int(value))
    if any(len(values) != frames for values in stats.values()):
        raise ValueError("Chroma audit did not inspect every encoded frame")
    max_delta = max(abs(value - 128) for values in stats.values() for value in values)
    return {"frames_checked": frames, "max_chroma_delta": max_delta}


def check_clay_video(video: Path, frames: int, ffmpeg: Path) -> dict:
    measured = measure_video_chroma(video, frames, ffmpeg)
    if measured["max_chroma_delta"] > 2:
        raise ValueError(
            f"Clay candidate retains chroma ({measured['max_chroma_delta']} levels from neutral U/V)"
        )
    return {**measured, "chroma_tolerance": 2}


def check_scene_files(scene: Path) -> None:
    """Verify authored scene files contain no symlinks or stray media sidecars."""
    scene = Path(scene)
    for path in scene.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(scene)
        if rel.parts[0] in ("vendor", ".github"):
            continue
        if rel.parts[0] != "case":
            continue
        if path.is_symlink():
            raise ValueError(f"Unexpected symlink in scene: {rel}")
        if path.suffix.lower() in (".mp4", ".webm", ".mov") and rel.as_posix() != "case/reconstruction.mp4":
            raise ValueError(f"Extra video inside the condition scene: {rel}")
