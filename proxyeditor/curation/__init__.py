"""Offline target-aligned ProxyTemp data curation pipeline (code only, no datasets)."""

from .pipeline import (
    compile_target_aligned_dataset,
    hash_grouped_split,
    pair_structural_prompts,
)

__all__ = [
    "compile_target_aligned_dataset",
    "pair_structural_prompts",
    "hash_grouped_split",
]
