"""Offline target-aligned data curation, prompt pairing, and hash-grouped leak-free splitting.

Implements the three-stage ProxyTemp-5K curation protocol (Paper Appendix B.3):
  1. Target-aligned 3D proxy compilation and 4-round VLM verification (observes V_src + V_tgt).
  2. Structural rendering prompt pairing from (V_src, P, c) strictly WITHOUT exposing V_tgt.
  3. Format verification (960x544, 24 FPS, 17n+5) and hash-grouped leak-free train/val split.
"""

from __future__ import annotations

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
from pathlib import Path
import random

from ..compiler.controller import digest, read, run_case, write
from ..engine.video import check_video
from ..stage2.prompt_enhancer import enhance_prompt, extract_harness_note, has_audio_stream


def load_pairs_jsonl(path: Path) -> list[dict]:
    """Load paired (id, source_video, target_video, original_prompt_en) rows from JSONL."""
    rows: list[dict] = []
    seen: set[str] = set()
    for line_no, raw in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        row = json.loads(line)
        cid = str(row.get("id") or row.get("case_id") or f"pair_{line_no:04d}")
        row["id"] = cid
        if cid in seen:
            raise ValueError(f"Duplicate case id {cid!r} at line {line_no}")
        seen.add(cid)
        if "original_prompt_en" not in row:
            row["original_prompt_en"] = row.get("editing_instruction") or row.get("instruction") or ""
        for req in ("source_video", "target_video", "original_prompt_en"):
            if not row.get(req):
                raise ValueError(f"Row {cid} missing required field {req!r}")
        rows.append(row)
    return rows


def compile_target_aligned_dataset(
    pairs: list[dict],
    output_dir: Path,
    runtime_factory,
    *,
    concurrency: int = 8,
) -> list[dict]:
    """Stage 1 (Target-Aligned): compile & verify proxies against ground-truth target videos."""
    output_dir = Path(output_dir).resolve()
    cases_dir = output_dir / "cases"
    cases_dir.mkdir(parents=True, exist_ok=True)

    results_by_id: dict[str, dict] = {}
    with ThreadPoolExecutor(max_workers=max(1, concurrency)) as pool:
        futures = {
            pool.submit(
                run_case,
                cases_dir / str(row["id"]),
                row,
                str(row["id"]),
                runtime_factory,
                inference=False,
            ): row
            for row in pairs
        }
        for future in as_completed(futures):
            row = futures[future]
            cid = str(row["id"])
            try:
                res = future.result()
            except Exception as exc:
                res = {"case_id": cid, "status": "error", "reason": f"{type(exc).__name__}: {exc}"}
            results_by_id[cid] = res
            print(f"[curation:compile] {cid}: {res.get('status')}", flush=True)

    ordered: list[dict] = []
    manifest_path = output_dir / "compiled.jsonl"
    with manifest_path.open("w", encoding="utf-8") as handle:
        for row in pairs:
            cid = str(row["id"])
            res = results_by_id[cid]
            case_root = cases_dir / cid
            merged = {
                "id": cid,
                "category_key": str(row.get("category_key") or "Temporal"),
                "original_prompt_en": str(row["original_prompt_en"]),
                "source_video": str(Path(row["source_video"]).resolve()),
                "target_video": str(Path(row["target_video"]).resolve()),
                "case_dir": str(case_root),
                "status": res.get("status"),
                "reason": res.get("reason"),
                "proxy_video": res.get("video"),
                "proxy_sha256": res.get("video_sha256"),
                "repairs": res.get("repairs"),
                "review": res.get("review"),
            }
            if merged["status"] == "passed":
                prep = read(case_root / "inputs/prepared.json")
                merged.update(
                    source_sha256=prep["source_sha256"],
                    target_sha256=prep["target_sha256"],
                    source_condition_video=str(case_root / "inputs/source_condition.mp4"),
                    target_condition_video=str(case_root / "inputs/target_condition.mp4"),
                    original_frame_count=prep["original_frame_count"],
                    target_original_frame_count=prep["target_original_frame_count"],
                    target_aligned_frame_count=prep["target_aligned_frame_count"],
                    active_rect=prep["active_rect"],
                )
            ordered.append(merged)
            handle.write(json.dumps(merged, ensure_ascii=False) + "\n")
    return ordered


def pair_structural_prompts(
    compiled_rows: list[dict],
    output_dir: Path,
    *,
    provider: str = "gemini",
    model: str | None = None,
    api_key: str | None = None,
    base_url: str | None = None,
    guides_dir: Path | None = None,
    auto_fetch_guides: bool = False,
    enhancer_fn=None,
    concurrency: int = 8,
    verify_videos: bool = True,
) -> list[dict]:
    """Stage 2 (Target-Free Prompt Pairing): generate H3 structural prompts from (V_src, P, c) ONLY."""
    output_dir = Path(output_dir).resolve()
    prompts_dir = output_dir / "prompts"
    prompts_dir.mkdir(parents=True, exist_ok=True)
    passed = [r for r in compiled_rows if r.get("status") == "passed"]

    def _process(row: dict) -> dict | None:
        cid = row["id"]
        case_dir = Path(row["case_dir"])
        src_cond = Path(row["source_condition_video"])
        tgt_cond = Path(row["target_condition_video"])
        proxy_video = Path(row["proxy_video"])
        aligned = int(row["target_aligned_frame_count"])
        if verify_videos:
            for video in (src_cond, tgt_cond, proxy_video):
                check_video(video, audio=False, frames=aligned)
        plan = read(case_dir / "scene/edit_plan.json")
        review = read(case_dir / "reviews" / f"{row['review']}.json") if row.get("review") else None
        harness_note = extract_harness_note(plan, review)
        prompt_file = prompts_dir / f"{cid}.txt"
        if prompt_file.is_file():
            enhanced = prompt_file.read_text(encoding="utf-8").strip()
        else:
            # STRICT TARGET ISOLATION: pass ONLY (V_src, P, c); never pass target_video!
            target_free_case = {
                "id": cid,
                "track": "temporal",
                "category_key": row.get("category_key", "Temporal"),
                "editing_instruction": row["original_prompt_en"],
                "source_path": str(src_cond),
                "source_audio_present": has_audio_stream(row["source_video"]) if Path(row["source_video"]).is_file() else False,
                "proxy_path": str(proxy_video),
                "visible_frames": int(row["target_original_frame_count"]),
                "aligned_frames": aligned,
                "fps": 24,
                "harness_note": harness_note,
            }
            if enhancer_fn is not None:
                res = enhancer_fn(target_free_case)
                enhanced = res["prompt"] if isinstance(res, dict) else str(res)
            else:
                res = enhance_prompt(
                    target_free_case,
                    provider=provider,
                    model=model,
                    api_key=api_key,
                    base_url=base_url,
                    guides_dir=guides_dir,
                    auto_fetch_guides=auto_fetch_guides,
                    include_proxy=True,
                )
                enhanced = res["prompt"]
            prompt_file.write_text(enhanced + "\n", encoding="utf-8")
        return {
            **row,
            "structural_prompt": enhanced,
            "structural_prompt_file": str(prompt_file),
            "structural_prompt_sha256": digest(prompt_file),
        }

    paired: list[dict] = []
    with ThreadPoolExecutor(max_workers=max(1, concurrency)) as pool:
        futures = {pool.submit(_process, row): row["id"] for row in passed}
        for future in as_completed(futures):
            cid = futures[future]
            try:
                item = future.result()
                if item is not None:
                    paired.append(item)
            except Exception as exc:
                print(f"[curation:prompt] {cid}: skipped ({type(exc).__name__}: {exc})", flush=True)
    paired.sort(key=lambda r: r["id"])
    return paired


def hash_grouped_split(
    records: list[dict],
    output_dir: Path,
    *,
    val_count: int = 100,
    val_ratio: float | None = None,
    seed: int = 20261103,
) -> dict:
    """Partition records atomically by connected components of (source_sha256, target_sha256).

    Guarantees zero footage overlap across the train/validation boundary: any two clips
    sharing a source or target video hash are always assigned to the same split.
    """
    output_dir = Path(output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    # Union-Find over record indices keyed by both source_sha256 and target_sha256
    parent = list(range(len(records)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    hash_owner: dict[str, int] = {}
    for idx, row in enumerate(records):
        for key in ("source_sha256", "target_sha256"):
            h = row.get(key)
            if not h:
                continue
            if h in hash_owner:
                union(idx, hash_owner[h])
            else:
                hash_owner[h] = idx

    groups_map: dict[int, list[dict]] = defaultdict(list)
    for idx, row in enumerate(records):
        groups_map[find(idx)].append(row)

    groups = sorted(groups_map.values(), key=lambda g: min(r["id"] for r in g))
    rng = random.Random(seed)
    rng.shuffle(groups)

    target_val = (
        round(len(records) * val_ratio)
        if val_ratio is not None
        else min(val_count, max(0, len(records) // 5 if len(records) < val_count * 2 else val_count))
    )

    train_rows: list[dict] = []
    val_rows: list[dict] = []
    for group in groups:
        if len(val_rows) < target_val and len(val_rows) + len(group) <= target_val + 2:
            val_rows.extend(group)
        else:
            train_rows.extend(group)

    # Verify strict zero-overlap invariant across source and target hashes
    train_hashes = {r[k] for r in train_rows for k in ("source_sha256", "target_sha256") if r.get(k)}
    val_hashes = {r[k] for r in val_rows for k in ("source_sha256", "target_sha256") if r.get(k)}
    overlap = train_hashes & val_hashes
    if overlap:
        raise AssertionError(f"Hash leakage across train/val boundary: {len(overlap)} shared hashes")

    for name, subset in (("train.jsonl", train_rows), ("val.jsonl", val_rows)):
        with (output_dir / name).open("w", encoding="utf-8") as handle:
            for row in sorted(subset, key=lambda r: r["id"]):
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")

    summary = {
        "total": len(records),
        "hash_groups": len(groups),
        "train_count": len(train_rows),
        "val_count": len(val_rows),
        "seed": seed,
        "shared_hashes_across_split": 0,
    }
    write(output_dir / "split_summary.json", summary)
    return summary
