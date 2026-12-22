#!/usr/bin/env python3
"""Offline Target-Aligned Data Curation CLI (Appendix B.3).

Unlike test-time Stage 1 inference (`scripts/run_stage1.py`, which sees ONLY source
video + instruction), offline training curation takes user-supplied paired videos
`(V_src, V_tgt, c)` and runs three stages:

  1. ``compile`` — Target-aligned 3D proxy compilation (`inference=False`):
     observes `V_src`, `V_tgt`, and `c` so the compiled 3D proxy faithfully mirrors
     the target edit geometry, contacts, and timing.
  2. ``prompts`` — Strictly target-free structural prompt pairing:
     pairs each accepted proxy with an enhanced MiniMax-H3 Ref2VA prompt generated
     from `(V_src, P, c)` ONLY (never exposing `V_tgt`).
  3. ``split`` — Leak-free hash-grouped train/val split:
     groups records via Union-Find over `(source_sha256, target_sha256)` so no
     source or target clip ever crosses between `train.jsonl` and `val.jsonl`.

Note: No training data or ProxyTemp-5K videos are distributed with this repository.
Supply your own JSONL where each row contains:
    {"id": "...", "source_video": "/path/src.mp4", "target_video": "/path/tgt.mp4", "editing_instruction": "..."}
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from proxyeditor.compiler.runtime import make_runtime_factory  # noqa: E402
from proxyeditor.curation.pipeline import (  # noqa: E402
    compile_target_aligned_dataset,
    hash_grouped_split,
    load_pairs_jsonl,
    pair_structural_prompts,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pairs-jsonl", type=Path, required=True, help="Input JSONL of paired (V_src, V_tgt, c) records.")
    parser.add_argument("--output-dir", type=Path, required=True, help="Output directory for compiled proxies, prompts, and splits.")
    parser.add_argument("--stage", choices=("all", "compile", "prompts", "split"), default="all")
    parser.add_argument(
        "--runtime", "--provider", dest="runtime",
        choices=("codex", "claude-code", "openai", "anthropic", "gemini"),
        default="codex",
    )
    parser.add_argument("--model", default=None, help="Model for target-aligned proxy compilation (default: kimi-k3.1-pro).")
    parser.add_argument("--api-key", default=None, help="API key for compilation runtime.")
    parser.add_argument("--base-url", default=None, help="Optional custom base URL.")
    parser.add_argument("--effort", default=None, help="Reasoning effort (default: high for codex, medium for claude-code).")
    parser.add_argument("--enhancer-model", default="gemini-3.1-pro-preview", help="Gemini model for target-free prompt pairing.")
    parser.add_argument("--gemini-api-key", default=None, help="Gemini API key (defaults to GEMINI_API_KEY).")
    parser.add_argument("--gemini-base-url", default=None, help="Optional custom Gemini base URL.")
    parser.add_argument("--guides-dir", type=Path, default=None, help="Directory with MiniMax-H3 prompt guides.")
    parser.add_argument("--no-fetch-guides", action="store_true", help="Disable auto-downloading official MiniMax-H3 prompt guides.")
    parser.add_argument("--workers", type=int, default=4, help="Concurrent workers.")
    parser.add_argument("--val-ratio", type=float, default=0.05, help="Validation split ratio for hash-grouped split.")
    parser.add_argument("--seed", type=int, default=42, help="Random seed for hash-grouped split.")
    args = parser.parse_args(argv)

    out_dir = args.output_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    pairs = load_pairs_jsonl(args.pairs_jsonl)
    compiled_jsonl = out_dir / "compiled/compiled.jsonl"
    paired_jsonl = out_dir / "paired_records.jsonl"

    if args.stage in ("all", "compile"):
        factory = make_runtime_factory(
            runtime=args.runtime,
            model=args.model,
            api_key=args.api_key,
            base_url=args.base_url,
            reasoning_effort=args.effort,
        )
        results = compile_target_aligned_dataset(
            pairs,
            out_dir / "compiled",
            factory,
            concurrency=args.workers,
        )
        passed = sum(1 for r in results if r.get("status") == "passed")
        print(f"[curation:compile] {passed}/{len(results)} passed -> {compiled_jsonl}", flush=True)

    if args.stage in ("all", "prompts"):
        if not compiled_jsonl.is_file():
            raise FileNotFoundError(f"Missing {compiled_jsonl}; run --stage compile first.")
        compiled_rows = [json.loads(line) for line in compiled_jsonl.read_text(encoding="utf-8").splitlines() if line.strip()]
        paired = pair_structural_prompts(
            compiled_rows,
            out_dir / "prompts",
            model=args.enhancer_model,
            api_key=args.gemini_api_key,
            base_url=args.gemini_base_url,
            guides_dir=args.guides_dir,
            auto_fetch_guides=not args.no_fetch_guides,
            concurrency=args.workers,
        )
        paired_jsonl.write_text(
            "\n".join(json.dumps(r, ensure_ascii=False) for r in paired) + "\n",
            encoding="utf-8",
        )
        print(f"[curation:prompts] {len(paired)} paired target-free prompts -> {paired_jsonl}", flush=True)

    if args.stage in ("all", "split"):
        src_jsonl = paired_jsonl if paired_jsonl.is_file() else compiled_jsonl
        if not src_jsonl.is_file():
            raise FileNotFoundError(f"Missing {paired_jsonl} and {compiled_jsonl}; run earlier stages first.")
        rows = [json.loads(line) for line in src_jsonl.read_text(encoding="utf-8").splitlines() if line.strip()]
        summary = hash_grouped_split(rows, out_dir / "splits", val_ratio=args.val_ratio, seed=args.seed)
        print(json.dumps(summary, indent=2), flush=True)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
