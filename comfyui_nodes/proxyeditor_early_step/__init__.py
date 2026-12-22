"""ComfyUI custom nodes for ProxyEditor early-step structural proxy conditioning.

During the first ``keep_steps`` Euler steps (default 5 of 20), the denoiser attends
to the full conditioning set (persistent source + optional reference assets + silent
3D proxy). For the remaining steps, the appended silent proxy is dropped while all
persistent references and their latents remain bit-identical.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
from pathlib import Path

import comfy.samplers
import comfy.utils
import folder_paths
import torch


def _tensor_sha256(value: torch.Tensor) -> str:
    raw = value.detach().contiguous().cpu().view(torch.uint8).numpy().tobytes()
    return hashlib.sha256(raw).hexdigest()


def _reference_snapshot(ref: dict) -> dict:
    result = {"kind": ref["kind"]}
    for key in ("latent", "audio_latent"):
        value = ref.get(key)
        result[key + "_sha256"] = _tensor_sha256(value) if value is not None else None
    for key in ("latent_t", "latent_h", "latent_w", "ref_audio_t"):
        if key in ref:
            result[key] = ref[key]
    return result


class ProxyEditorEarlyStepGuider(comfy.samplers.CFGGuider):
    """CFGGuider switching from full (source + proxy) to base (source only) at ``keep_steps``."""

    def __init__(self, model, base, full, keep_steps: int):
        super().__init__(model)
        if len(base) != 1 or len(full) != 1:
            raise ValueError("One unscheduled conditioning entry per branch is required.")
        refs = full[0][1]["minimax_refs"]
        if len(refs) < 2 or refs[-1]["kind"] != "video" or refs[-1].get("audio_latent") is not None:
            raise ValueError("Append exactly one silent proxy video after all persistent references.")
        if base[0][1].get("minimax_refs"):
            raise ValueError("Encode base text/vision without VAEs; share persistent references from full.")
        self.persistent_reference_count = len(refs) - 1
        base_meta = dict(base[0][1], minimax_refs=list(refs[:-1]))
        self.inner_set_conds({"base": [[base[0][0], base_meta]], "full": full})
        self.keep_steps = int(keep_steps)
        self.trace: list[dict] = []
        self.audit: dict = {}

    def inner_sample(
        self,
        noise,
        latent_image,
        device,
        sampler,
        sigmas,
        denoise_mask,
        callback,
        disable_pbar,
        seed,
        latent_shapes=None,
    ):
        self.sigma_values = tuple(sigmas[:-1].detach().cpu().tolist())
        if not 0 <= self.keep_steps <= len(self.sigma_values):
            raise ValueError("keep_steps must lie within the actual sampling step count.")
        self.trace = []
        self.condition_snapshots = {}
        streams = comfy.utils.unpack_latents(noise, latent_shapes)
        self.audit = {
            "keep_steps": self.keep_steps,
            "steps": len(self.sigma_values),
            "seed": seed,
            "persistent_reference_count": self.persistent_reference_count,
            "sigmas": sigmas.detach().cpu().tolist(),
            "initial_noise_sha256": [_tensor_sha256(stream) for stream in streams],
        }
        return super().inner_sample(
            noise,
            latent_image,
            device,
            sampler,
            sigmas,
            denoise_mask,
            callback,
            disable_pbar,
            seed,
            latent_shapes=latent_shapes,
        )

    def predict_noise(self, x, timestep, model_options=None, seed=None):
        model_options = {} if model_options is None else model_options
        sigma = float(timestep.flatten()[0])
        i = min(range(len(self.sigma_values)), key=lambda j: abs(self.sigma_values[j] - sigma))
        if not math.isclose(self.sigma_values[i], sigma, rel_tol=1e-6, abs_tol=1e-7):
            raise ValueError("Model evaluation is outside the approved Euler sigma grid.")
        branch = "full" if i < self.keep_steps else "base"
        cond = self.conds[branch]
        payload = cond[0]["model_conds"]["minimax_payload"].cond
        refs = payload["refs"]
        expected = self.persistent_reference_count + int(branch == "full")
        if len(refs) != expected:
            raise ValueError("The selected MiniMax-H3 condition has the wrong reference count.")
        if branch not in self.condition_snapshots:
            snapshots = [_reference_snapshot(ref) for ref in refs]
            self.condition_snapshots[branch] = {
                "reference_kinds": [ref["kind"] for ref in refs],
                "reference_latent_sha256": [s["latent_sha256"] for s in snapshots],
                "reference_audio_latent_sha256": [s["audio_latent_sha256"] for s in snapshots],
                "references": snapshots,
                "qwen_condition_sha256": _tensor_sha256(cond[0]["model_conds"]["c_crossattn"].cond),
                "token_tags_sha256": _tensor_sha256(payload["text_token_tags"]),
                "layout_segments": payload["layout"].segments,
                "reference_noise_seed": payload["seed"],
            }
        if len(self.condition_snapshots) == 2:
            base_snap, full_snap = (self.condition_snapshots[key] for key in ("base", "full"))
            if (
                base_snap["references"] != full_snap["references"][:-1]
                or base_snap["reference_noise_seed"] != full_snap["reference_noise_seed"]
            ):
                raise ValueError("A persistent image/video/audio reference changed at the early-step boundary.")
        row = {"step": i + 1, "sigma": sigma, "branch": branch, "reference_count": len(refs)}
        if i in (0, self.keep_steps):
            row["state_sha256"] = _tensor_sha256(x)
        self.trace.append(row)
        logging.info("[PROXYEDITOR-EARLY] %s", json.dumps(row))
        return comfy.samplers.sampling_function(
            self.inner_model,
            x,
            timestep,
            None,
            cond,
            1.0,
            model_options=model_options,
            seed=seed,
        )


# Backward-compatible class alias for archived workflows.
OmniEditCWMEarlyStepGuider = ProxyEditorEarlyStepGuider


class ProxyEditorEarlyStepNode:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "model": ("MODEL",),
                "base_conditioning": ("CONDITIONING",),
                "full_conditioning": ("CONDITIONING",),
                "keep_steps": ("INT", {"default": 5, "min": 0, "max": 1000}),
            }
        }

    RETURN_TYPES = ("GUIDER",)
    FUNCTION = "build"
    CATEGORY = "sampling/proxyeditor"

    def build(self, model, base_conditioning, full_conditioning, keep_steps):
        return (ProxyEditorEarlyStepGuider(model, base_conditioning, full_conditioning, keep_steps),)


class ProxyEditorSamplingAuditNode:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "guider": ("GUIDER",),
                "samples": ("LATENT",),
                "filename_prefix": ("STRING", {"default": "proxyeditor/audit"}),
            }
        }

    RETURN_TYPES = ()
    OUTPUT_NODE = True
    FUNCTION = "save"
    CATEGORY = "sampling/proxyeditor"

    def save(self, guider, samples, filename_prefix):
        expected = list(range(1, guider.audit["steps"] + 1))
        if [row["step"] for row in guider.trace] != expected:
            raise ValueError("Expected exactly one model evaluation per approved Euler step.")
        expected_branches = [
            "full" if i < guider.keep_steps else "base" for i in range(guider.audit["steps"])
        ]
        if [row["branch"] for row in guider.trace] != expected_branches:
            raise ValueError("The early-step branch schedule changed.")
        result = dict(guider.audit, trace=guider.trace, conditions=guider.condition_snapshots)
        values = samples["samples"]
        streams = values.unbind() if values.is_nested else [values]
        result["final_latent_sha256"] = [_tensor_sha256(stream) for stream in streams]
        directory, name, counter, subfolder, _ = folder_paths.get_save_image_path(
            filename_prefix,
            folder_paths.get_output_directory(),
        )
        filename = f"{name}_{counter:05}_.conditioning.json"
        Path(directory, filename).write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        return {"ui": {"proxyeditor_audit": [{"filename": filename, "subfolder": subfolder, "type": "output"}]}}


NODE_CLASS_MAPPINGS = {
    "ProxyEditorEarlyStepGuider": ProxyEditorEarlyStepNode,
    "ProxyEditorSamplingAudit": ProxyEditorSamplingAuditNode,
    # Backward-compatible aliases for existing ComfyUI graphs
    "OmniEditCWMEarlyStepGuider": ProxyEditorEarlyStepNode,
    "OmniEditCWMSamplingAudit": ProxyEditorSamplingAuditNode,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "ProxyEditorEarlyStepGuider": "ProxyEditor Early-Step Guider",
    "ProxyEditorSamplingAudit": "ProxyEditor Sampling Audit",
    "OmniEditCWMEarlyStepGuider": "ProxyEditor Early-Step Guider (Legacy Alias)",
    "OmniEditCWMSamplingAudit": "ProxyEditor Sampling Audit (Legacy Alias)",
}
