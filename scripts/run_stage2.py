#!/usr/bin/env python3
"""Stage 2 CLI: Structural Prompt Enhancement + Early-Step MiniMax-H3 ComfyUI Renderer.

Single-clip example:
    python scripts/run_stage2.py \\
      --source examples/clip.mp4 \\
      --proxy runs/demo_stage1/cases/case_0001/proxy.mp4 \\
      --plan-json runs/demo_stage1/cases/case_0001/scene/edit_plan.json \\
      --instruction "Delay the girl raising her hand by two seconds." \\
      --output runs/demo_stage2/edited.mp4 \\
      --comfy-url http://127.0.0.1:8188

Batch JSONL example (exports ``<task_id>.mp4`` directly into ``--output-dir``):
    python scripts/run_stage2.py \\
      --input-jsonl stage2_tasks.jsonl \\
      --output-dir runs/batch_stage2 \\
      --comfy-url http://127.0.0.1:8188
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from proxyeditor.stage2.prompt_enhancer import (  # noqa: E402
    enhance_prompt,
    extract_harness_note,
    has_audio_stream,
)
from proxyeditor.stage2.render import (  # noqa: E402
    ComfyUIClient,
    export_edited_video,
    prepare_source_condition,
)
from proxyeditor.stage2.workflow import (  # noqa: E402
    DEFAULT_LORA,
    build_base_workflow,
    build_proxyeditor_workflow,
)


def _infer_ref_kind(path: str | None) -> str | None:
    if not path:
        return None
    suffix = Path(path).suffix.lower()
    if suffix == ".mp4":
        return "video"
    if suffix in {".png", ".jpg", ".jpeg", ".webp"}:
        return "image"
    raise ValueError(f"Unsupported reference extension: {path}")


def _resolve_prompt(item: dict, src_meta: dict, args) -> tuple[str, dict | None]:
    if item.get("prompt_text"):
        return str(item["prompt_text"]), None
    if item.get("prompt_file"):
        return Path(item["prompt_file"]).read_text(encoding="utf-8").strip(), None
    if args.skip_enhance:
        return str(item["editing_instruction"]), None

    harness_note = item.get("harness_note")
    if harness_note is None and item.get("plan_json"):
        plan = json.loads(Path(item["plan_json"]).read_text(encoding="utf-8"))
        harness_note = extract_harness_note(plan)

    ref_path = item.get("reference")
    ref_kind = item.get("reference_kind") or _infer_ref_kind(ref_path)
    enh_case = {
        "id": item["case_id"],
        "track": item.get("track", "general"),
        "category_key": item.get("category_key", item.get("track", "general")),
        "editing_instruction": item["editing_instruction"],
        "source_path": src_meta["condition_path"],
        "source_audio_present": bool(src_meta.get("condition_has_audio", False)),
        "reference_path": ref_path,
        "reference_kind": ref_kind,
        "reference_audio_present": bool(ref_path and ref_kind == "video" and has_audio_stream(ref_path)),
        "proxy_path": item.get("proxy_video"),
        "visible_frames": src_meta["original_frame_count"],
        "aligned_frames": src_meta["aligned_frame_count"],
        "fps": src_meta["fps"],
        "harness_note": harness_note,
    }
    res = enhance_prompt(
        enh_case,
        model=args.enhancer_model,
        api_key=args.gemini_api_key,
        base_url=args.gemini_base_url,
        guides_dir=args.guides_dir,
        auto_fetch_guides=not args.no_fetch_guides,
        include_proxy=not args.base_only,
    )
    return res["prompt"], res


def run_one_item(item: dict, dest_mp4: Path, work_dir: Path, client: ComfyUIClient | None, args) -> dict:
    src_meta = prepare_source_condition(item["source_video"], work_dir / "normalized_sources")
    prompt_text, enh_res = _resolve_prompt(item, src_meta, args)

    case_dir = work_dir / "cases" / item["case_id"]
    case_dir.mkdir(parents=True, exist_ok=True)
    prompt_path = case_dir / "h3_prompt.en.txt"
    prompt_path.write_text(prompt_text + "\n", encoding="utf-8")

    ref_path = item.get("reference")
    ref_kind = item.get("reference_kind") or _infer_ref_kind(ref_path)

    if args.dump_workflow:
        src_name = Path(src_meta["condition_path"]).name
        proxy_name = Path(item["proxy_video"]).name if item.get("proxy_video") else ""
        ref_name = Path(ref_path).name if ref_path else None
    else:
        assert client is not None
        src_name = client.stage_input(src_meta["condition_path"])
        proxy_name = client.stage_input(item["proxy_video"]) if (not args.base_only and item.get("proxy_video")) else ""
        ref_name = client.stage_input(ref_path) if ref_path else None

    if args.base_only:
        graph = build_base_workflow(
            source_file=src_name,
            prompt=prompt_text,
            length=src_meta["aligned_frame_count"],
            prefix=f"proxyeditor/{item['case_id']}",
            reference_file=ref_name,
            reference_kind=ref_kind,
            seed=args.seed,
            use_dense_cudnn=args.use_dense_cudnn,
        )
    else:
        if not proxy_name:
            raise ValueError(f"{item['case_id']}: --proxy is required unless --base-only is set")
        graph = build_proxyeditor_workflow(
            source_file=src_name,
            proxy_file=proxy_name,
            prompt=prompt_text,
            length=src_meta["aligned_frame_count"],
            prefix=f"proxyeditor/{item['case_id']}",
            reference_file=ref_name,
            reference_kind=ref_kind,
            keep_steps=args.keep_steps,
            seed=args.seed,
            lora_name=None if args.no_lora else args.lora_name,
            use_dense_cudnn=args.use_dense_cudnn,
        )

    wf_path = case_dir / "workflow.json"
    wf_path.write_text(json.dumps(graph, indent=2) + "\n", encoding="utf-8")
    if args.dump_workflow:
        return {"case_id": item["case_id"], "status": "workflow_dumped", "workflow": str(wf_path), "prompt": str(prompt_path)}

    assert client is not None
    raw_mp4 = case_dir / "raw_h3.mp4"
    client.run_workflow(graph, raw_mp4, timeout=args.timeout)
    out_info = export_edited_video(
        raw_mp4,
        dest_mp4,
        visible_frames=src_meta["original_frame_count"],
        active_rect=src_meta["active_rect"],
        raw_duration=src_meta["raw_duration"],
        time_compressed=src_meta["time_compressed"],
    )
    receipt = {
        "case_id": item["case_id"],
        "status": "passed",
        "output_video": str(dest_mp4.resolve()),
        "workflow": str(wf_path),
        "prompt_path": str(prompt_path),
        "enhanced": enh_res is not None,
        "video_info": out_info,
    }
    (case_dir / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    return receipt


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--source", type=Path, help="Single input source video (MP4).")
    mode.add_argument("--input-jsonl", type=Path, help="Batch JSONL of Stage 2 cases.")
    parser.add_argument("--proxy", type=Path, default=None, help="Stage 1 3D proxy MP4 (required unless --base-only).")
    parser.add_argument("--instruction", default="", help="Original editing instruction.")
    parser.add_argument("--reference", type=Path, default=None, help="Optional official reference image or video.")
    parser.add_argument("--plan-json", type=Path, default=None, help="Optional Stage 1 edit_plan.json for harness notes.")
    parser.add_argument("--prompt-file", type=Path, default=None, help="Pre-written 6-section H3 prompt file.")
    parser.add_argument("--skip-enhance", action="store_true", help="Pass --instruction directly without VLM enhancement.")
    parser.add_argument("--case-id", default="case_0001", help="Case ID for single-clip runs.")
    parser.add_argument("--output", type=Path, default=None, help="Output MP4 path (single-clip mode).")
    parser.add_argument("--output-dir", type=Path, default=None, help="Output directory (batch mode; writes <task_id>.mp4).")
    parser.add_argument("--comfy-url", default="http://127.0.0.1:8188", help="Running ComfyUI server URL.")
    parser.add_argument("--comfy-input-dir", type=Path, default=None, help="Optional local ComfyUI input/ dir for zero-copy staging.")
    parser.add_argument("--comfy-output-dir", type=Path, default=None, help="Optional local ComfyUI output/ dir.")
    parser.add_argument("--keep-steps", type=int, default=5, help="Early-step proxy conditioning steps (default: 5).")
    parser.add_argument("--seed", type=int, default=42, help="Sampling noise seed.")
    parser.add_argument("--lora-name", default=DEFAULT_LORA, help="LoRA filename inside ComfyUI/models/loras/.")
    parser.add_argument("--no-lora", action="store_true", help="Run early-step proxy workflow without LoRA.")
    parser.add_argument("--base-only", action="store_true", help="Run no-proxy H3-Open INT8 baseline workflow.")
    parser.add_argument("--use-dense-cudnn", action="store_true", help="Enable optional MiniMaxH3DenseCudnn node.")
    parser.add_argument("--enhancer-model", default="gemini-3.1-pro-preview", help="Gemini model for prompt enhancement.")
    parser.add_argument("--gemini-api-key", default=None, help="Gemini API key (defaults to GEMINI_API_KEY).")
    parser.add_argument("--gemini-base-url", default=None, help="Optional custom Gemini REST base URL.")
    parser.add_argument("--guides-dir", type=Path, default=None, help="Directory with MiniMax-H3 prompt guides.")
    parser.add_argument("--no-fetch-guides", action="store_true", help="Disable auto-downloading official MiniMax-H3 prompt guides.")
    parser.add_argument("--timeout", type=int, default=2400, help="Per-clip ComfyUI timeout in seconds.")
    parser.add_argument("--dump-workflow", action="store_true", help="Only write ComfyUI workflow.json without calling ComfyUI.")
    args = parser.parse_args(argv)

    client = None if args.dump_workflow else ComfyUIClient(
        args.comfy_url,
        comfy_input_dir=args.comfy_input_dir,
        comfy_output_dir=args.comfy_output_dir,
    )

    if args.source:
        if not args.output:
            parser.error("--output is required in single-clip mode")
        item = {
            "case_id": args.case_id,
            "source_video": str(args.source.resolve(strict=True)),
            "proxy_video": str(args.proxy.resolve(strict=True)) if args.proxy else None,
            "editing_instruction": args.instruction,
            "reference": str(args.reference.resolve(strict=True)) if args.reference else None,
            "plan_json": str(args.plan_json.resolve(strict=True)) if args.plan_json else None,
            "prompt_file": str(args.prompt_file.resolve(strict=True)) if args.prompt_file else None,
        }
        work_dir = args.output.resolve().parent / f"{args.case_id}_work"
        rec = run_one_item(item, args.output.resolve(), work_dir, client, args)
        print(json.dumps(rec, indent=2), flush=True)
        return 0

    if not args.output_dir:
        parser.error("--output-dir is required in batch mode")
    out_dir = args.output_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    records = []
    for idx, line in enumerate(args.input_jsonl.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        raw = json.loads(line)
        cid = str(raw.get("task_id") or raw.get("case_id") or raw.get("id") or f"case_{idx:04d}")
        raw["case_id"] = cid
        dest = out_dir / f"{cid}.mp4"
        rec = run_one_item(raw, dest, out_dir / "_work", client, args)
        records.append(rec)
        print(f"[stage2] {cid}: {rec['status']} -> {dest}", flush=True)

    (out_dir / "stage2_results.jsonl").write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n",
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
