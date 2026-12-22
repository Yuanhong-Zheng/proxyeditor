#!/usr/bin/env python3
"""Download official MiniMax-H3 base weights and ProxyEditor Stage 2 LoRA weights.

Base weights are downloaded directly from the official ComfyUI quantized MiniMax-H3
repository (`Comfy-Org/MiniMax-H3`, derived from `MiniMaxAI/MiniMax-H3`), and the
ProxyEditor rank-32 LoRA is downloaded from `zyh200727/ProxyEditor`.

Example:
    python scripts/download_models.py --models-dir /path/to/ComfyUI/models --verify-sha256
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from proxyeditor.stage2.prompt_enhancer import load_h3_prompt_guides  # noqa: E402

MODEL_MANIFEST = [
    {
        "group": "base",
        "repo_id": "Comfy-Org/MiniMax-H3",
        "repo_filename": "diffusion_models/minimax_h3_ref2va_pruned_int8_convrot.safetensors",
        "alt_repo_filenames": ["split_files/diffusion_models/minimax_h3_ref2va_pruned_int8_convrot.safetensors"],
        "target_relpath": "diffusion_models/minimax_h3_ref2va_pruned_int8_convrot.safetensors",
        "sha256": "9255f52b6677845ad238f20dfaafa94727053694127ab7f255c048f0f9365779",
        "size_hint": "19.53 GiB",
    },
    {
        "group": "base",
        "repo_id": "Comfy-Org/MiniMax-H3",
        "repo_filename": "text_encoders/qwen3vl_32b_minimax_h3_int8_convrot.safetensors",
        "alt_repo_filenames": ["split_files/text_encoders/qwen3vl_32b_minimax_h3_int8_convrot.safetensors"],
        "target_relpath": "text_encoders/qwen3vl_32b_minimax_h3_int8_convrot.safetensors",
        "sha256": "bc2ced0fbea64757fa9acddccfc0b3f4819d1dcf1da6c124d690d368be283923",
        "size_hint": "25.28 GiB",
    },
    {
        "group": "base",
        "repo_id": "Comfy-Org/MiniMax-H3",
        "repo_filename": "vae/minimax_h3_video_vae_fp16.safetensors",
        "alt_repo_filenames": ["split_files/vae/minimax_h3_video_vae_fp16.safetensors"],
        "target_relpath": "vae/minimax_h3_video_vae_fp16.safetensors",
        "sha256": "7c1f131492e7eddacaac9069a61b81bdd39de5cc96561e677c5eab1cdce5e522",
        "size_hint": "4.85 GiB",
    },
    {
        "group": "base",
        "repo_id": "Comfy-Org/MiniMax-H3",
        "repo_filename": "vae/minimax_h3_audio_vae_fp32.safetensors",
        "alt_repo_filenames": ["split_files/vae/minimax_h3_audio_vae_fp32.safetensors"],
        "target_relpath": "vae/minimax_h3_audio_vae_fp32.safetensors",
        "sha256": "8e505d95dd1561d47abd43d4238fd40d9bb1ae9e147ed0a4cba778d76ae4db48",
        "size_hint": "0.56 GiB",
    },
    {
        "group": "lora",
        "repo_id": "zyh200727/ProxyEditor",
        "repo_filename": "proxyeditor_minimax_h3_int8_lora.safetensors",
        "alt_repo_filenames": [],
        "target_relpath": "loras/proxyeditor_minimax_h3_int8_lora.safetensors",
        "sha256": "41cda46c22e7846b31223047ec8b737d53941bb5923cf7a0ae4d7b748f1ebbd8",
        "size_hint": "591.56 MiB",
    },
]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(4 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def select_entries(*, lora_only: bool = False, base_only: bool = False) -> list[dict]:
    if lora_only and base_only:
        raise ValueError("Cannot pass both --lora-only and --base-only")
    if lora_only:
        return [e for e in MODEL_MANIFEST if e["group"] == "lora"]
    if base_only:
        return [e for e in MODEL_MANIFEST if e["group"] == "base"]
    return list(MODEL_MANIFEST)


def download_entry(entry: dict, models_dir: Path, *, verify: bool = False, token: str | None = None) -> Path:
    from huggingface_hub import hf_hub_download

    dest = models_dir / entry["target_relpath"]
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_file():
        if not verify:
            print(f"[skip] {dest} already exists")
            return dest
        got = sha256_file(dest)
        if got == entry["sha256"]:
            print(f"[ok]   {dest} (SHA256 verified)")
            return dest
        print(f"[warn] {dest} SHA256 mismatch ({got[:12]} != {entry['sha256'][:12]}), re-downloading...")

    candidates = [entry["repo_filename"], *entry["alt_repo_filenames"]]
    cached_path = None
    last_err = None
    for filename in candidates:
        try:
            print(f"[dl]   {entry['repo_id']} :: {filename} ({entry['size_hint']})")
            cached_path = Path(hf_hub_download(repo_id=entry["repo_id"], filename=filename, token=token))
            break
        except Exception as exc:
            last_err = exc
    if cached_path is None:
        raise RuntimeError(f"Failed to download {entry['target_relpath']} from {entry['repo_id']}: {last_err}")

    shutil.copyfile(cached_path, dest)
    if verify:
        got = sha256_file(dest)
        if got != entry["sha256"]:
            dest.unlink(missing_ok=True)
            raise RuntimeError(
                f"SHA256 mismatch for {dest}: got {got}, expected {entry['sha256']}"
            )
        print(f"[ok]   {dest} (SHA256 verified)")
    else:
        print(f"[ok]   {dest}")
    return dest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--models-dir",
        type=Path,
        default=Path("models"),
        help="Target ComfyUI models directory (creates diffusion_models/, text_encoders/, vae/, loras/).",
    )
    parser.add_argument("--lora-only", action="store_true", help="Download only ProxyEditor LoRA weights.")
    parser.add_argument("--base-only", action="store_true", help="Download only MiniMax-H3 base weights.")
    parser.add_argument("--verify-sha256", action="store_true", help="Verify SHA256 digests after download.")
    parser.add_argument("--token", default=None, help="Optional Hugging Face access token.")
    parser.add_argument(
        "--download-prompt-guides",
        type=Path,
        default=None,
        help="Optionally download official MiniMax-H3 prompt writing guides into this directory.",
    )
    parser.add_argument("--dry-run", action="store_true", help="Print planned downloads as JSON and exit.")
    args = parser.parse_args(argv)

    entries = select_entries(lora_only=args.lora_only, base_only=args.base_only)
    if args.dry_run:
        plan = [
            {
                "repo_id": e["repo_id"],
                "repo_filename": e["repo_filename"],
                "destination": str((args.models_dir / e["target_relpath"]).resolve()),
                "size_hint": e["size_hint"],
                "sha256": e["sha256"],
            }
            for e in entries
        ]
        print(json.dumps(plan, indent=2))
        return 0

    for entry in entries:
        download_entry(entry, args.models_dir, verify=args.verify_sha256, token=args.token)

    if args.download_prompt_guides is not None:
        load_h3_prompt_guides(args.download_prompt_guides, auto_fetch=True)
        print(f"[ok]   MiniMax-H3 prompt writing guides saved to {args.download_prompt_guides}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
