#!/usr/bin/env python3
"""Prepare synchronized 5-way OmniEdit-Bench comparison videos, posters, and reference thumbnails."""

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
CASES_DIR = DIST / "assets/cases"

# Curated 12 OmniEdit-Bench showcase cases (3 per visual track)
# Each entry maps: slug -> (benchmark_id, poster_fraction)
SELECTED_CASES = [
    # Temporal (In-Domain, trained on ProxyTemp-5K)
    ("te-delay", "Te_Temporal_delay_02", 0.50),
    ("te-growth", "Te_Gradual_state_change_10", 0.88),
    ("te-trajectory", "Te_Motion_trajectory_change_06", 0.72),
    # Reasoning (Zero-Shot OOD)
    ("re-knots", "Re_Causal_reasoning_editing_06", 0.78),
    ("re-bowling", "Re_Spatial_reasoning_editing_09", 0.88),
    ("re-hourglass", "Re_Temporal_reasoning_editing_06", 0.75),
    # Reference (Zero-Shot OOD)
    ("ref-cube", "Ref_Reference_size_shape_change_10", 0.55),
    ("ref-starry", "Ref_Reference_global_style_change_04", 0.55),
    ("ref-blossom", "Ref_Reference_season_change_02", 0.55),
    # Spatial (Zero-Shot OOD)
    ("sp-sketch", "Sp_Object_style_change_06", 0.50),
    ("sp-swap", "Sp_Object_location_swap_06", 0.50),
    ("sp-canoe", "Sp_Object_location_change_02", 0.55),
]

TARGET_W = 960
TARGET_H = 544
TARGET_FPS = 24


def file_sha256(path: Path) -> str:
    h = sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def probe_video(path: Path) -> dict:
    cmd = [
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=codec_name,pix_fmt,width,height,r_frame_rate,nb_frames,duration",
        "-show_entries", "format=duration,size",
        "-of", "json", str(path),
    ]
    out = json.loads(subprocess.check_output(cmd).decode())
    st = out["streams"][0]
    fmt = out["format"]
    num, den = map(int, st["r_frame_rate"].split("/"))
    fps = round(num / den, 4)
    duration = float(st.get("duration") or fmt.get("duration") or 0.0)
    frames = int(st["nb_frames"]) if st.get("nb_frames") and str(st["nb_frames"]).isdigit() else int(round(duration * fps))
    return {
        "codec": st["codec_name"],
        "pix_fmt": st["pix_fmt"],
        "width": int(st["width"]),
        "height": int(st["height"]),
        "fps": fps,
        "frames": frames,
        "duration": duration,
        "bytes": int(fmt["size"]),
    }


def transcode_view(src: Path, dst: Path, target_duration: float, crf: int = 23) -> dict:
    dst.parent.mkdir(parents=True, exist_ok=True)
    vf = (
        f"scale={TARGET_W}:{TARGET_H}:force_original_aspect_ratio=decrease,"
        f"pad={TARGET_W}:{TARGET_H}:(ow-iw)/2:(oh-ih)/2:color=black,"
        f"fps={TARGET_FPS}"
    )
    cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-i", str(src),
        "-an",
        "-t", f"{target_duration:.6f}",
        "-vf", vf,
        "-c:v", "libx264",
        "-preset", "medium",
        "-crf", str(crf),
        "-pix_fmt", "yuv420p",
        "-profile:v", "high",
        "-level", "4.0",
        "-movflags", "+faststart",
        "-threads", "2",
        str(dst),
    ]
    subprocess.run(cmd, check=True)
    return probe_video(dst)


def extract_poster(video_path: Path, poster_path: Path, t_sec: float) -> dict:
    cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-ss", f"{max(0.0, t_sec):.3f}",
        "-i", str(video_path),
        "-frames:v", "1",
        "-q:v", "3",
        str(poster_path),
    ]
    subprocess.run(cmd, check=True)
    return {
        "src": poster_path.relative_to(DIST).as_posix(),
        "bytes": poster_path.stat().st_size,
        "sha256": file_sha256(poster_path),
    }


def prepare_reference_image(src_img: Path, dst_img: Path) -> dict:
    dst_img.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-i", str(src_img),
        "-vf", "scale='min(480,iw)':'min(480,ih)':force_original_aspect_ratio=decrease",
        "-q:v", "3",
        str(dst_img),
    ]
    subprocess.run(cmd, check=True)
    out = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height", "-of", "json", str(dst_img),
    ]).decode())
    st = out["streams"][0]
    return {
        "src": dst_img.relative_to(DIST).as_posix(),
        "width": int(st["width"]),
        "height": int(st["height"]),
        "bytes": dst_img.stat().st_size,
        "sha256": file_sha256(dst_img),
    }


def process_case(slug: str, bench_id: str, poster_frac: float, item: dict, proxy_path: Path) -> tuple[str, dict, dict]:
    arms = item["arms"]
    pe_path = Path(arms["ProxyEditor"]["video_path"])
    h3_path = Path(arms["H3-Open"]["video_path"])
    w3_path = Path(arms["Wan 3.0"]["video_path"])
    src_path = Path(item["source_path"])

    pe_info = probe_video(pe_path)
    w3_info = probe_video(w3_path)
    src_info = probe_video(src_path)
    # Use the common playable duration across all five views so loop playback stays locked
    common_duration = min(pe_info["duration"], w3_info["duration"], src_info["duration"])
    target_frames = max(1, int(round(common_duration * TARGET_FPS)))
    common_duration = target_frames / TARGET_FPS
    poster_t = min(common_duration - 1.0 / TARGET_FPS, common_duration * poster_frac)

    out_dir = CASES_DIR / slug
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    role_sources = [
        ("source", src_path, 23),
        ("proxy", proxy_path, 22),
        ("h3-open", h3_path, 23),
        ("wan3", w3_path, 23),
        ("proxyeditor", pe_path, 22),
    ]

    media_items = []
    prov_items = []
    for role, in_path, crf in role_sources:
        out_mp4 = out_dir / f"{role}.mp4"
        out_jpg = out_dir / f"{role}.jpg"
        info = transcode_view(in_path, out_mp4, common_duration, crf=crf)
        poster_info = extract_poster(out_mp4, out_jpg, poster_t)
        rel_mp4 = out_mp4.relative_to(DIST).as_posix()
        rel_jpg = out_jpg.relative_to(DIST).as_posix()

        score_map = {
            "h3-open": arms["H3-Open"]["gemini_score"]["overall_score"],
            "wan3": arms["Wan 3.0"]["gemini_score"]["overall_score"],
            "proxyeditor": arms["ProxyEditor"]["gemini_score"]["overall_score"],
        }
        entry = {
            "role": role,
            "src": rel_mp4,
            "poster": rel_jpg,
            "width": info["width"],
            "height": info["height"],
            "fps": TARGET_FPS,
            "frames": info["frames"],
            "duration": info["duration"],
        }
        if role in score_map:
            entry["score"] = round(float(score_map[role]), 2)
        media_items.append(entry)
        prov_items.append({
            "role": role,
            "src": rel_mp4,
            "width": info["width"],
            "height": info["height"],
            "fps": TARGET_FPS,
            "frames": info["frames"],
            "duration": info["duration"],
            "bytes": info["bytes"],
            "published_file_sha256": file_sha256(out_mp4),
            "source_file_sha256": file_sha256(in_path),
            "faststart": True,
            "poster": poster_info,
        })

    ref_info = None
    if item.get("reference_path"):
        ref_info = prepare_reference_image(Path(item["reference_path"]), out_dir / "reference.jpg")

    actual_duration = min(x["frames"] for x in media_items) / TARGET_FPS
    media_case = {
        "benchmark_id": bench_id,
        "track": item["track"],
        "category": item["category"],
        "fps": TARGET_FPS,
        "duration": actual_duration,
        "media": media_items,
    }
    if ref_info:
        media_case["reference"] = {
            "src": ref_info["src"],
            "width": ref_info["width"],
            "height": ref_info["height"],
        }

    prov_case = {
        "benchmark_id": bench_id,
        "track": item["track"],
        "category": item["category"],
        "proxy_schedule": {
            "source_condition_steps": list(range(1, 21)),
            "proxy_condition_steps": list(range(1, 6)),
            "backbone": "MiniMax-H3 (INT8)",
            "adapter": "ProxyEditor LoRA (ProxyTemp-5K, rank 32)",
            "shift": 12.0,
        },
        "scores_gemini_3_1_pro": {
            "h3-open": round(float(arms["H3-Open"]["gemini_score"]["overall_score"]), 2),
            "wan3": round(float(arms["Wan 3.0"]["gemini_score"]["overall_score"]), 2),
            "proxyeditor": round(float(arms["ProxyEditor"]["gemini_score"]["overall_score"]), 2),
        },
        "media": prov_items,
    }
    if ref_info:
        prov_case["reference"] = ref_info
    return slug, media_case, prov_case


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True, help="OmniEdit-Bench unified evaluation manifest JSON")
    parser.add_argument("--proxy-jsonl", type=Path, required=True, help="Edit-local 3D proxy dataset.jsonl")
    parser.add_argument("--workers", type=int, default=4, help="Parallel case workers (keep CPU usage moderate)")
    args = parser.parse_args()

    manifest = json.loads(args.manifest.read_text())
    by_id = {c["id"]: c for c in manifest["cases"]}
    proxy_map = {}
    with args.proxy_jsonl.open() as f:
        for line in f:
            row = json.loads(line)
            if not row.get("video"):
                continue
            cid = row.get("case_id") or row.get("id") or Path(row["video"]).parent.name
            proxy_map[cid] = Path(row["video"])

    # Clean old deprecated showcase folders first
    if CASES_DIR.exists():
        shutil.rmtree(CASES_DIR)
    CASES_DIR.mkdir(parents=True, exist_ok=True)

    media_cases = {}
    prov_cases = {}
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futs = []
        for slug, bench_id, poster_frac in SELECTED_CASES:
            futs.append(pool.submit(process_case, slug, bench_id, poster_frac, by_id[bench_id], proxy_map[bench_id]))
        for fut in as_completed(futs):
            slug, m_case, p_case = fut.result()
            media_cases[slug] = m_case
            prov_cases[slug] = p_case
            total_mb = sum(x["bytes"] for x in p_case["media"]) / (1024 * 1024)
            print(f"[OK] {slug:15s} ({m_case['benchmark_id']}) dur={m_case['duration']:.2f}s size={total_mb:.2f}MB")

    # Preserve canonical selection order
    ordered_media = {slug: media_cases[slug] for slug, _, _ in SELECTED_CASES}
    ordered_prov = {slug: prov_cases[slug] for slug, _, _ in SELECTED_CASES}

    (DIST / "data").mkdir(parents=True, exist_ok=True)
    (DIST / "data/media.json").write_text(json.dumps({
        "benchmark": "OmniEdit-Bench",
        "views": ["source", "proxy", "h3-open", "wan3", "proxyeditor"],
        "cases": ordered_media,
    }, ensure_ascii=False, indent=2) + "\n")
    (DIST / "data/media-provenance.json").write_text(json.dumps({
        "benchmark": "OmniEdit-Bench",
        "evaluator": "google/gemini-3.1-pro-preview",
        "cases": ordered_prov,
    }, ensure_ascii=False, indent=2) + "\n")

    total_bytes = sum(p.stat().st_size for p in CASES_DIR.rglob("*") if p.is_file())
    print(f"Prepared {len(SELECTED_CASES)} cases ({len(SELECTED_CASES)*5} videos): {total_bytes / (1024*1024):.1f} MB total")


if __name__ == "__main__":
    main()
