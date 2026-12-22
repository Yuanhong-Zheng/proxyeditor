"""Stage 2 structural flow rendering: prompt enhancement, ComfyUI graphs, and video export."""

from .prompt_enhancer import (
    PROXY_ROLE,
    SECTIONS,
    build_asset_manifest,
    build_proxy_prompt_request,
    enhance_prompt,
    extract_harness_note,
    load_h3_prompt_guides,
    validate_h3_prompt,
)
from .render import ComfyUIClient, export_edited_video, prepare_source_condition
from .workflow import (
    DEFAULT_AUDIO_VAE,
    DEFAULT_CLIP,
    DEFAULT_LORA,
    DEFAULT_UNET,
    DEFAULT_VIDEO_VAE,
    MANUAL_SIGMAS,
    build_base_workflow,
    build_proxyeditor_workflow,
)

__all__ = [
    "ComfyUIClient",
    "DEFAULT_AUDIO_VAE",
    "DEFAULT_CLIP",
    "DEFAULT_LORA",
    "DEFAULT_UNET",
    "DEFAULT_VIDEO_VAE",
    "MANUAL_SIGMAS",
    "PROXY_ROLE",
    "SECTIONS",
    "build_asset_manifest",
    "build_base_workflow",
    "build_proxy_prompt_request",
    "build_proxyeditor_workflow",
    "enhance_prompt",
    "export_edited_video",
    "extract_harness_note",
    "load_h3_prompt_guides",
    "prepare_source_condition",
    "validate_h3_prompt",
]
