#!/usr/bin/env python3
"""Stage 1 CLI: Run the ProxyEditor Edit-Local 3D Proxy Compiler (test-time inference).

Single-clip example (Codex CLI + Kimi K3.1 Pro, paper default):
    python scripts/run_stage1.py \\
      --source examples/clip.mp4 \\
      --instruction "Delay the girl raising her hand by two seconds." \\
      --output runs/demo_stage1 \\
      --runtime codex --model kimi-k3.1-pro

Zero-retraining alternative (Claude Code CLI + Claude Opus 5.5):
    python scripts/run_stage1.py \\
      --source examples/clip.mp4 \\
      --instruction "Delay the girl raising her hand by two seconds." \\
      --output runs/demo_stage1 \\
      --runtime claude-code --model claude-opus-5-5

Batch JSONL example (each line: {"case_id", "source_video", "editing_instruction", optional "reference"}):
    python scripts/run_stage1.py \\
      --input-jsonl tasks.jsonl \\
      --output runs/batch_stage1 \\
      --workers 4
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
from pathlib import Path
import shutil
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from proxyeditor.compiler.controller import run_case  # noqa: E402
from proxyeditor.compiler.runtime import make_runtime_factory  # noqa: E402


def _infer_reference_kind(path: str | None) -> str | None:
    if not path:
        return None
    suffix = Path(path).suffix.lower()
    if suffix == ".mp4":
        return "video"
    if suffix in {".png", ".jpg", ".jpeg", ".webp"}:
        return "image"
    raise ValueError(f"Unsupported reference file extension: {path}")


def _normalize_row(raw: dict, idx: int) -> dict:
    case_id = str(raw.get("case_id") or raw.get("id") or f"case_{idx:04d}")
    instruction = str(raw.get("editing_instruction") or raw.get("original_prompt_en") or raw.get("prompt") or "").strip()
    if not instruction:
        raise ValueError(f"{case_id}: missing editing_instruction")
    ref = raw.get("reference") or raw.get("reference_path")
    ref_kind = raw.get("reference_kind") or _infer_reference_kind(ref)
    track = raw.get("track") or ("reference" if ref else "general")
    return {
        "id": case_id,
        "case_id": case_id,
        "track": track,
        "category_key": str(raw.get("category_key") or raw.get("category") or track),
        "original_prompt_en": instruction,
        "source_video": str(Path(raw["source_video"]).resolve(strict=True)),
        "reference": str(Path(ref).resolve(strict=True)) if ref else None,
        "reference_kind": ref_kind,
    }


def _load_rows(args) -> list[dict]:
    if args.input_jsonl:
        rows = []
        for idx, line in enumerate(args.input_jsonl.read_text(encoding="utf-8").splitlines(), 1):
            line = line.strip()
            if not line:
                continue
            rows.append(_normalize_row(json.loads(line), idx))
        return rows
    return [
        _normalize_row(
            {
                "case_id": args.case_id,
                "source_video": str(args.source),
                "editing_instruction": args.instruction,
                "reference": str(args.reference) if args.reference else None,
                "track": args.track,
            },
            1,
        )
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    src_group = parser.add_mutually_exclusive_group(required=True)
    src_group.add_argument("--source", type=Path, help="Single input source video (MP4).")
    src_group.add_argument("--input-jsonl", type=Path, help="Batch JSONL of editing cases.")
    parser.add_argument("--instruction", default="", help="Editing instruction (required with --source).")
    parser.add_argument("--reference", type=Path, default=None, help="Optional reference image or video.")
    parser.add_argument("--case-id", default="case_0001", help="Case ID for single-clip runs.")
    parser.add_argument("--track", default=None, help="Optional editing track label (spatial/temporal/reasoning/reference).")
    parser.add_argument("--output", type=Path, required=True, help="Output directory for Stage 1 proxies & receipts.")
    parser.add_argument(
        "--runtime", "--provider", dest="runtime",
        choices=("codex", "claude-code", "openai", "anthropic", "gemini"),
        default="codex",
        help="Stage 1 agent runtime (default: codex; paper also evaluates claude-code).",
    )
    parser.add_argument("--model", default=None, help="Model name (defaults: kimi-k3.1-pro for codex, claude-opus-5-5 for claude-code).")
    parser.add_argument("--api-key", default=None, help="API key (defaults to provider environment variable or CLI login).")
    parser.add_argument("--base-url", default=None, help="Optional custom OpenAI/Anthropic/Gemini base URL.")
    parser.add_argument("--effort", default=None, help="Reasoning effort (defaults: high for codex, medium for claude-code).")
    parser.add_argument("--workers", type=int, default=1, help="Number of concurrent cases for batch mode.")
    args = parser.parse_args(argv)

    if args.source and not args.instruction.strip():
        parser.error("--instruction is required when using --source")

    rows = _load_rows(args)
    output_root = args.output.resolve()
    output_root.mkdir(parents=True, exist_ok=True)

    factory = make_runtime_factory(
        runtime=args.runtime,
        model=args.model,
        api_key=args.api_key,
        base_url=args.base_url,
        reasoning_effort=args.effort,
    )

    def _run_one(row: dict) -> dict:
        case_dir = output_root / "cases" / row["case_id"]
        result = run_case(
            case_dir,
            row,
            row["case_id"],
            factory,
            inference=True,
        )
        proxy_export = None
        if result.get("status") == "passed" and result.get("video"):
            dst = case_dir / "proxy.mp4"
            shutil.copyfile(result["video"], dst)
            proxy_export = str(dst)
        return dict(
            result,
            case_id=row["case_id"],
            source_video=row["source_video"],
            editing_instruction=row["original_prompt_en"],
            proxy_video=proxy_export or result.get("video"),
            result_receipt=str(case_dir / "result.json"),
            plan_json=str(case_dir / "scene/edit_plan.json"),
        )

    records: list[dict] = []
    if args.workers <= 1 or len(rows) == 1:
        for row in rows:
            rec = _run_one(row)
            records.append(rec)
            print(f"[stage1] {rec['case_id']}: status={rec.get('status')} video={rec.get('video')}", flush=True)
    else:
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            futs = {pool.submit(_run_one, row): row["case_id"] for row in rows}
            for fut in as_completed(futs):
                cid = futs[fut]
                rec = fut.result()
                records.append(rec)
                print(f"[stage1] {cid}: status={rec.get('status')} video={rec.get('video')}", flush=True)

    records.sort(key=lambda r: r["case_id"])
    manifest_path = output_root / "stage1_results.jsonl"
    manifest_path.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n",
        encoding="utf-8",
    )
    passed = sum(1 for r in records if r.get("status") == "passed")
    print(f"[stage1] finished: {passed}/{len(records)} passed -> {manifest_path}", flush=True)
    return 0 if passed == len(records) else 1


if __name__ == "__main__":
    raise SystemExit(main())
