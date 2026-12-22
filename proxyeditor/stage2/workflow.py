"""ComfyUI workflow builders for ProxyEditor Stage 2 and H3-Open INT8 baseline."""

from __future__ import annotations

from ..engine.video import FPS, HEIGHT, KEEP_STEPS, SEED, WIDTH

DEFAULT_UNET = "minimax_h3_ref2va_pruned_int8_convrot.safetensors"
DEFAULT_CLIP = "qwen3vl_32b_minimax_h3_int8_convrot.safetensors"
DEFAULT_VIDEO_VAE = "minimax_h3_video_vae_fp16.safetensors"
DEFAULT_AUDIO_VAE = "minimax_h3_audio_vae_fp32.safetensors"
DEFAULT_LORA = "proxyeditor_minimax_h3_int8_lora.safetensors"

# Exact 20-step shifted Euler sigma schedule (shift_video=12.0) used in training and evaluation.
MANUAL_SIGMAS = (
    "1.00000000000000000, 0.99563318490982056, 0.99082565307617188, 0.98550730943679810, "
    "0.97959184646606445, 0.97297298908233643, 0.96551722288131714, 0.95705521106719971, "
    "0.94736838340759277, 0.93617022037506104, 0.92307692766189575, 0.90756297111511230, "
    "0.88888889551162720, 0.86597937345504761, 0.83720928430557251, 0.80000001192092896, "
    "0.75000000000000000, 0.67924529314041138, 0.57142859697341919, 0.38709679245948792, "
    "0.00000000000000000"
)


def _model_loader_nodes(
    *,
    unet_name: str,
    clip_name: str,
    video_vae_name: str,
    audio_vae_name: str,
) -> dict:
    return {
        "1": {
            "class_type": "UNETLoader",
            "inputs": {
                "unet_name": unet_name,
                "weight_dtype": "default",
            },
        },
        "2": {
            "class_type": "CLIPLoader",
            "inputs": {
                "clip_name": clip_name,
                "type": "minimax",
                "device": "default",
            },
        },
        "3": {
            "class_type": "VAELoader",
            "inputs": {"vae_name": video_vae_name},
        },
        "4": {
            "class_type": "VAELoader",
            "inputs": {"vae_name": audio_vae_name},
        },
    }


def build_proxyeditor_workflow(
    *,
    source_file: str,
    proxy_file: str,
    prompt: str,
    length: int,
    prefix: str = "proxyeditor/out",
    reference_file: str | None = None,
    reference_kind: str | None = None,
    keep_steps: int = KEEP_STEPS,
    seed: int = SEED,
    width: int = WIDTH,
    height: int = HEIGHT,
    fps: float = float(FPS),
    shift_video: float = 12.0,
    shift_audio: float = 3.0,
    lora_name: str | None = DEFAULT_LORA,
    lora_strength: float = 1.0,
    unet_name: str = DEFAULT_UNET,
    clip_name: str = DEFAULT_CLIP,
    video_vae_name: str = DEFAULT_VIDEO_VAE,
    audio_vae_name: str = DEFAULT_AUDIO_VAE,
    use_dense_cudnn: bool = False,
    guider_node: str = "ProxyEditorEarlyStepGuider",
    audit_node: str = "ProxyEditorSamplingAudit",
) -> dict:
    """Build the exact ProxyEditor Stage 2 ComfyUI workflow graph.

    Parameters match the paper's Stage 2 structural flow renderer:
    - ``LoraLoaderBypassModelOnly`` (rank-32 FP32 LoRA, ``strength_model=1.0``)
    - ``MiniMaxH3SigmaShift(shift_video=12.0, shift_audio=3.0)``
    - ``ProxyEditorEarlyStepGuider(keep_steps=5)`` on exact 20-step ``MANUAL_SIGMAS``
    - Persistent references (``<Video 1>`` source + optional ``<Picture 1>`` or ``<Video 2>``
      official reference) stay active across all 20 steps; the appended silent 3D proxy is
      dropped automatically after step ``keep_steps``.
    """
    graph = _model_loader_nodes(
        unet_name=unet_name,
        clip_name=clip_name,
        video_vae_name=video_vae_name,
        audio_vae_name=audio_vae_name,
    )
    graph["5"] = {"class_type": "LoadVideo", "inputs": {"file": source_file}}
    graph["6"] = {"class_type": "GetVideoComponents", "inputs": {"video": ["5", 0]}}
    graph["40"] = {"class_type": "LoadVideo", "inputs": {"file": proxy_file}}
    graph["41"] = {"class_type": "GetVideoComponents", "inputs": {"video": ["40", 0]}}

    full_inputs: dict = {
        "clip": ["2", 0],
        "vae": ["3", 0],
        "audio_vae": ["4", 0],
        "prompt": prompt,
        "width": int(width),
        "height": int(height),
        "length": int(length),
        "ref_image_size": "match",
        "ref_videos.ref_video_0": ["6", 0],
    }
    base_inputs: dict = {
        "clip": ["2", 0],
        "prompt": prompt,
        "width": int(width),
        "height": int(height),
        "length": int(length),
        "ref_image_size": "match",
        "ref_videos.ref_video_0": ["6", 0],
    }

    if reference_file and reference_kind == "image":
        graph["30"] = {"class_type": "LoadImage", "inputs": {"image": reference_file}}
        full_inputs["ref_images.ref_image_0"] = ["30", 0]
        base_inputs["ref_images.ref_image_0"] = ["30", 0]
        full_inputs["ref_videos.ref_video_1"] = ["41", 0]
    elif reference_file and reference_kind == "video":
        graph["30"] = {"class_type": "LoadVideo", "inputs": {"file": reference_file}}
        graph["31"] = {"class_type": "GetVideoComponents", "inputs": {"video": ["30", 0]}}
        full_inputs["ref_videos.ref_video_1"] = ["31", 0]
        base_inputs["ref_videos.ref_video_1"] = ["31", 0]
        full_inputs["ref_videos.ref_video_2"] = ["41", 0]
    elif reference_file:
        raise ValueError(f"Unsupported reference_kind: {reference_kind!r}")
    else:
        full_inputs["ref_videos.ref_video_1"] = ["41", 0]

    graph["9"] = {"class_type": "MiniMaxH3ReferenceToVideo", "inputs": full_inputs}
    graph["20"] = {"class_type": "MiniMaxH3ReferenceToVideo", "inputs": base_inputs}

    model_ref = ["1", 0]
    if lora_name:
        graph["22"] = {
            "class_type": "LoraLoaderBypassModelOnly",
            "inputs": {
                "model": model_ref,
                "lora_name": lora_name,
                "strength_model": float(lora_strength),
            },
        }
        model_ref = ["22", 0]

    graph["10"] = {"class_type": "RandomNoise", "inputs": {"noise_seed": int(seed)}}
    graph["11"] = {
        "class_type": "MiniMaxH3SigmaShift",
        "inputs": {
            "model": model_ref,
            "shift_video": float(shift_video),
            "shift_audio": float(shift_audio),
        },
    }
    guider_model_ref = ["11", 0]
    if use_dense_cudnn:
        graph["65"] = {"class_type": "MiniMaxH3DenseCudnn", "inputs": {"model": guider_model_ref}}
        guider_model_ref = ["65", 0]

    graph["12"] = {
        "class_type": guider_node,
        "inputs": {
            "model": guider_model_ref,
            "base_conditioning": ["20", 0],
            "full_conditioning": ["9", 0],
            "keep_steps": int(keep_steps),
        },
    }
    graph["13"] = {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler"}}
    graph["14"] = {"class_type": "ManualSigmas", "inputs": {"sigmas": MANUAL_SIGMAS}}
    graph["15"] = {
        "class_type": "SamplerCustomAdvanced",
        "inputs": {
            "noise": ["10", 0],
            "guider": ["12", 0],
            "sampler": ["13", 0],
            "sigmas": ["14", 0],
            "latent_image": ["9", 1],
        },
    }
    graph["16"] = {"class_type": "VAEDecode", "inputs": {"samples": ["15", 0], "vae": ["3", 0]}}
    graph["17"] = {"class_type": "VAEDecodeAudio", "inputs": {"samples": ["15", 0], "vae": ["4", 0]}}
    graph["18"] = {
        "class_type": "CreateVideo",
        "inputs": {"images": ["16", 0], "audio": ["17", 0], "fps": float(fps), "bit_depth": 8},
    }
    graph["19"] = {
        "class_type": "SaveVideo",
        "inputs": {
            "video": ["18", 0],
            "filename_prefix": prefix,
            "format": "mp4",
            "codec": "auto",
        },
    }
    if audit_node:
        graph["21"] = {
            "class_type": audit_node,
            "inputs": {
                "guider": ["12", 0],
                "samples": ["15", 0],
                "filename_prefix": prefix,
            },
        }
    return graph


def build_base_workflow(
    *,
    source_file: str,
    prompt: str,
    length: int,
    prefix: str = "h3_base/out",
    reference_file: str | None = None,
    reference_kind: str | None = None,
    seed: int = SEED,
    width: int = WIDTH,
    height: int = HEIGHT,
    fps: float = float(FPS),
    shift_video: float = 12.0,
    shift_audio: float = 3.0,
    unet_name: str = DEFAULT_UNET,
    clip_name: str = DEFAULT_CLIP,
    video_vae_name: str = DEFAULT_VIDEO_VAE,
    audio_vae_name: str = DEFAULT_AUDIO_VAE,
    use_dense_cudnn: bool = False,
) -> dict:
    """Build the no-proxy H3-Open INT8 baseline ComfyUI workflow for side-by-side comparison."""
    graph = _model_loader_nodes(
        unet_name=unet_name,
        clip_name=clip_name,
        video_vae_name=video_vae_name,
        audio_vae_name=audio_vae_name,
    )
    graph["5"] = {"class_type": "LoadVideo", "inputs": {"file": source_file}}
    graph["6"] = {"class_type": "GetVideoComponents", "inputs": {"video": ["5", 0]}}

    cond_inputs: dict = {
        "clip": ["2", 0],
        "vae": ["3", 0],
        "audio_vae": ["4", 0],
        "prompt": prompt,
        "width": int(width),
        "height": int(height),
        "length": int(length),
        "ref_image_size": "match",
        "ref_videos.ref_video_0": ["6", 0],
    }
    if reference_file and reference_kind == "image":
        graph["30"] = {"class_type": "LoadImage", "inputs": {"image": reference_file}}
        cond_inputs["ref_images.ref_image_0"] = ["30", 0]
    elif reference_file and reference_kind == "video":
        graph["30"] = {"class_type": "LoadVideo", "inputs": {"file": reference_file}}
        graph["31"] = {"class_type": "GetVideoComponents", "inputs": {"video": ["30", 0]}}
        cond_inputs["ref_videos.ref_video_1"] = ["31", 0]
    elif reference_file:
        raise ValueError(f"Unsupported reference_kind: {reference_kind!r}")

    graph["9"] = {"class_type": "MiniMaxH3ReferenceToVideo", "inputs": cond_inputs}
    graph["10"] = {"class_type": "RandomNoise", "inputs": {"noise_seed": int(seed)}}
    graph["11"] = {
        "class_type": "MiniMaxH3SigmaShift",
        "inputs": {
            "model": ["1", 0],
            "shift_video": float(shift_video),
            "shift_audio": float(shift_audio),
        },
    }
    guider_model_ref = ["11", 0]
    if use_dense_cudnn:
        graph["65"] = {"class_type": "MiniMaxH3DenseCudnn", "inputs": {"model": guider_model_ref}}
        guider_model_ref = ["65", 0]

    graph["12"] = {
        "class_type": "BasicGuider",
        "inputs": {"model": guider_model_ref, "conditioning": ["9", 0]},
    }
    graph["13"] = {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler"}}
    graph["14"] = {"class_type": "ManualSigmas", "inputs": {"sigmas": MANUAL_SIGMAS}}
    graph["15"] = {
        "class_type": "SamplerCustomAdvanced",
        "inputs": {
            "noise": ["10", 0],
            "guider": ["12", 0],
            "sampler": ["13", 0],
            "sigmas": ["14", 0],
            "latent_image": ["9", 1],
        },
    }
    graph["16"] = {"class_type": "VAEDecode", "inputs": {"samples": ["15", 0], "vae": ["3", 0]}}
    graph["17"] = {"class_type": "VAEDecodeAudio", "inputs": {"samples": ["15", 0], "vae": ["4", 0]}}
    graph["18"] = {
        "class_type": "CreateVideo",
        "inputs": {"images": ["16", 0], "audio": ["17", 0], "fps": float(fps), "bit_depth": 8},
    }
    graph["19"] = {
        "class_type": "SaveVideo",
        "inputs": {
            "video": ["18", 0],
            "filename_prefix": prefix,
            "format": "mp4",
            "codec": "auto",
        },
    }
    return graph
