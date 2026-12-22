#!/usr/bin/env python3
"""End-to-End ProxyEditor CLI: Stage 1 (3D Proxy Compiler) -> Prompt Enhancer -> Stage 2 (ComfyUI).

Example:
    python scripts/run_end2end.py \\
      --source examples/clip.mp4 \\
      --instruction "Delay the girl raising her hand by two seconds." \\
      --output-dir runs/demo_e2e \\
      --runtime codex --model kimi-k3.1-pro \\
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

from proxyeditor.compiler.controller import run_case  # noqa: E402
from proxyeditor.compiler.runtime import make_runtime_factory  # noqa: E402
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
from proxyeditor.stage2.workflow import DEFAULT_LORA, build_proxyeditor_workflow  # noqa: E402


def _infer_ref_kind(path: Path | None) -> str | None:
    if path is None:
        return None
    suffix = path.suffix.lower()
    if suffix == ".mp4":
        return "video"
    if suffix in {".png", ".jpg", ".jpeg", ".webp"}:
        return "image"
    raise ValueError(f"Unsupported reference extension: {path}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="Input source video (MP4).")
    parser.add_argument("--instruction", required=True, help="Natural-language editing instruction.")
    parser.add_argument("--reference", type=Path, default=None, help="Optional official reference image or video.")
    parser.add_argument("--case-id", default="demo_0001", help="Identifier for this editing run.")
    parser.add_argument("--output-dir", type=Path, required=True, help="Output directory for all stages.")

    # Stage 1 coding-agent runtime options
    parser.add_argument(
        "--runtime", "--provider", dest="runtime",
        choices=("codex", "claude-code", "openai", "anthropic", "gemini"),
        default="codex",
    )
    parser.add_argument("--model", default=None, help="Stage 1 model (default: kimi-k3.1-pro for codex, claude-opus-5-5 for claude-code).")
    parser.add_argument("--api-key", default=None, help="Stage 1 API key.")
    parser.add_argument("--base-url", default=None, help="Optional Stage 1 base URL.")
    parser.add_argument("--effort", default=None, help="Reasoning effort (default: high for codex, medium for claude-code).")

    # Stage 1.5 prompt enhancer options
    parser.add_argument("--enhancer-model", default="gemini-3.1-pro-preview", help="Gemini model for prompt enhancement.")
    parser.add_argument("--gemini-api-key", default=None, help="Gemini API key (defaults to GEMINI_API_KEY).")
    parser.add_argument("--gemini-base-url", default=None, help="Optional custom Gemini base URL.")
    parser.add_argument("--guides-dir", type=Path, default=None, help="Directory with MiniMax-H3 prompt guides.")
    parser.add_argument("--no-fetch-guides", action="store_true", help="Disable auto-downloading official MiniMax-H3 prompt guides.")
    parser.add_argument("--skip-enhance", action="store_true", help="Skip Stage 1.5 enhancement and pass raw instruction.")

    # Stage 2 ComfyUI options
    parser.add_argument("--comfy-url", default="http://127.0.0.1:8188", help="Running ComfyUI server URL.")
    parser.add_argument("--comfy-input-dir", type=Path, default=None, help="Optional local ComfyUI input/ directory.")
    parser.add_argument("--comfy-output-dir", type=Path, default=None, help="Optional local ComfyUI output/ directory.")
    parser.add_argument("--keep-steps", type=int, default=5, help="Early-step proxy conditioning steps (default: 5).")
    parser.add_argument("--seed", type=int, default=42, help="Sampling seed.")
    parser.add_argument("--lora-name", default=DEFAULT_LORA, help="LoRA filename inside ComfyUI/models/loras/.")
    parser.add_argument("--use-dense-cudnn", action="store_true", help="Enable optional MiniMaxH3DenseCudnn node.")
    args = parser.parse_args(argv)

    out_dir = args.output_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    ref_kind = _infer_ref_kind(args.reference)
    src_path = args.source.resolve(strict=True)

    # 1. Stage 1: Edit-Local 3D Proxy Compiler
    row = {
        "id": args.case_id,
        "case_id": args.case_id,
        "track": "reference" if args.reference else "general",
        "category_key": "reference" if args.reference else "general",
        "original_prompt_en": args.instruction,
        "source_video": str(src_path),
        "reference": str(args.reference.resolve(strict=True)) if args.reference else None,
        "reference_kind": ref_kind,
    }
    factory = make_runtime_factory(
        runtime=args.runtime,
        model=args.model,
        api_key=args.api_key,
        base_url=args.base_url,
        reasoning_effort=args.effort,
    )
    print(f"[1/3] Running Stage 1 Edit-Local Proxy Compiler for {args.case_id}...", flush=True)
    stage1_dir = out_dir / "stage1"
    s1 = run_case(
        stage1_dir,
        row,
        args.case_id,
        factory,
        inference=True,
    )
    if s1.get("status") != "passed":
        raise RuntimeError(f"Stage 1 failed: {s1}")
    proxy_video = Path(s1["video"]).resolve(strict=True)
    plan = json.loads((stage1_dir / "scene/edit_plan.json").read_text(encoding="utf-8"))
    harness_note = extract_harness_note(plan)
    print(f"[1/3] Stage 1 proxy ready: {proxy_video}", flush=True)

    # 2. Stage 1.5: Structural Prompt Enhancement
    src_meta = prepare_source_condition(src_path, out_dir / "stage2/normalized_sources")
    if args.skip_enhance:
        prompt_text = args.instruction
    else:
        print(f"[2/3] Enhancing MiniMax-H3 structural prompt...", flush=True)
        enh_res = enhance_prompt(
            {
                "id": args.case_id,
                "track": row["track"],
                "category_key": row["category_key"],
                "editing_instruction": args.instruction,
                "source_path": src_meta["condition_path"],
                "source_audio_present": bool(src_meta.get("condition_has_audio", False)),
                "reference_path": row["reference"],
                "reference_kind": ref_kind,
                "reference_audio_present": bool(
                    row["reference"] and ref_kind == "video" and has_audio_stream(row["reference"])
                ),
                "proxy_path": str(proxy_video),
                "visible_frames": src_meta["original_frame_count"],
                "aligned_frames": src_meta["aligned_frame_count"],
                "fps": src_meta["fps"],
                "harness_note": harness_note,
            },
            model=args.enhancer_model,
            api_key=args.gemini_api_key,
            base_url=args.gemini_base_url,
            guides_dir=args.guides_dir,
            auto_fetch_guides=not args.no_fetch_guides,
            include_proxy=True,
        )
        prompt_text = enh_res["prompt"]
    (out_dir / "stage2/h3_prompt.en.txt").write_text(prompt_text + "\n", encoding="utf-8")

    # 3. Stage 2: Early-Step ComfyUI Structural Flow Renderer
    print(f"[3/3] Rendering final video via ComfyUI ({args.comfy_url})...", flush=True)
    client = ComfyUIClient(
        args.comfy_url,
        comfy_input_dir=args.comfy_input_dir,
        comfy_output_dir=args.comfy_output_dir,
    )
    src_name = client.stage_input(src_meta["condition_path"])
    proxy_name = client.stage_input(proxy_video)
    ref_name = client.stage_input(row["reference"]) if row["reference"] else None
    graph = build_proxyeditor_workflow(
        source_file=src_name,
        proxy_file=proxy_name,
        prompt=prompt_text,
        length=src_meta["aligned_frame_count"],
        prefix=f"proxyeditor/{args.case_id}",
        reference_file=ref_name,
        reference_kind=ref_kind,
        keep_steps=args.keep_steps,
        seed=args.seed,
        lora_name=args.lora_name,
        use_dense_cudnn=args.use_dense_cudnn,
    )
    (out_dir / "stage2/workflow.json").write_text(json.dumps(graph, indent=2) + "\n", encoding="utf-8")
    raw_mp4 = client.run_workflow(graph, out_dir / "stage2/raw_h3.mp4")
    final_mp4 = out_dir / f"{args.case_id}_edited.mp4"
    info = export_edited_video(
        raw_mp4,
        final_mp4,
        visible_frames=src_meta["original_frame_count"],
        active_rect=src_meta["active_rect"],
        raw_duration=src_meta["raw_duration"],
        time_compressed=src_meta["time_compressed"],
    )
    summary = {
        "case_id": args.case_id,
        "proxy_video": str(proxy_video),
        "edited_video": str(final_mp4),
        "video_info": info,
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
