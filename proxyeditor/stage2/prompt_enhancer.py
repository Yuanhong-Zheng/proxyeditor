"""Stage 1.5 / Stage 2 structural prompt enhancer for MiniMax-H3 Ref2VA.

Generates the six-section English MiniMax-H3 Ref2VA prompt strictly from
test-time / target-free inputs:
  - Source video ``<Video 1>`` (and optional source audio ``<Audio 1>``)
  - Optional reference image ``<Picture 1>`` or reference video ``<Video 2>``
  - Stage 1 silent 3D structural proxy (``<Video 2>`` or ``<Video 3>``)
  - Original editing instruction and optional Stage 1 harness notes

Target ground-truth videos are never read or exposed.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time
from typing import Any

import requests

SECTIONS = (
    "subject_definitions",
    "summary",
    "retention_analysis",
    "detailed_description",
    "overall_soundscape",
    "non_diegetic_music",
)
SECTION_PATTERN = re.compile(r"^\s*(" + "|".join(SECTIONS) + r")\s*:", re.M)
ASSET_PATTERN = re.compile(r"<\s*(?:Video|Audio|Picture|Image|Reference)\s+\d+\s*>", re.I)

UPSTREAM_H3_GUIDE_URLS = {
    "SKILL.md": "https://raw.githubusercontent.com/MiniMax-AI/MiniMax-H3/main/skills/h3-prompt-writing/SKILL.md",
    "references/ref-en.txt": "https://raw.githubusercontent.com/MiniMax-AI/MiniMax-H3/main/skills/h3-prompt-writing/references/ref-en.txt",
    "references/base-en.txt": "https://raw.githubusercontent.com/MiniMax-AI/MiniMax-H3/main/skills/h3-prompt-writing/references/base-en.txt",
}

PROXY_ROLE = """<Video 2> is the partial structural proxy for the edit. Determine which person or object in <Video 2> corresponds to which person or object in <Video 1>, using the original edit instruction, appearance, position, and interaction in the two videos. Match by identity rather than position alone when framing changes. Keep separate actors and separate props distinct. A newly introduced subject may have no source counterpart; describe the introduction as requested. State clear correspondences in subject_definitions.

Apply only the proxy cues that support this edit, such as the requested change in motion, pose, contact, gaze, timing, composition, or camera track. Distinguish edited subjects, necessary interaction partners, and static landmarks that reveal a camera or boundary change. Follow the portions readily visible in <Video 2> where they agree with the original instruction. If the requested edit is only partly demonstrated, preserve the instruction and describe the intended state without claiming the proxy shows the missing part. Preserve source appearance, scene context, textures, lighting, and unrelated action, except where the instruction explicitly changes them. Geometry, proxy material, simplified colors, and sparse background are illustrative; a source element absent from the proxy may still belong in the final scene. Decide preservation, replacement, or removal from the original instruction and source. <Video 2> supplies no audio. In retention_analysis, state which specific structural relationship comes from <Video 2> and which surrounding details come from <Video 1>. In detailed_description use those roles to describe one coherent edited video.

If optional harness notes are supplied, use them as cues for where to look. Verify mapping and activity against the two attached videos and edit instruction before describing them. The notes list what the proxy was built to represent. An omitted item refers to proxy construction; it gives no independent instruction for final video content. Keep internal IDs, review language, and JSON out of the H3 prompt."""

_FALLBACK_SKILL = """# MiniMax H3 Prompt Writing (Ref2VA Summary)
Write a plain-text English MiniMax-H3 Ref2VA prompt containing exactly six ordered sections:
subject_definitions, summary, retention_analysis, detailed_description, overall_soundscape, non_diegetic_music.
Keep reference tags (<Video 1>, <Video 2>, <Video 3>, <Picture 1>, <Audio 1>) strictly consistent with the asset manifest.
"""

_FALLBACK_REF_GUIDE = """Ref2VA six-section format:
subject_definitions: Define each key subject/object and state clear correspondences across <Video 1>, any reference asset, and the structural proxy.
summary: Concise single-paragraph overview of the edited clip matching the source duration.
retention_analysis: Explicitly list what appearance, textures, lighting, and context are retained from <Video 1>, what structural motion/pose/layout comes from the proxy, and what attribute comes from any reference asset.
detailed_description: Chronological shot description grounded in the attached videos and edit instruction.
overall_soundscape: Describe diegetic ambient and action sounds consistent with the source audio track (or natural quiet ambience when silent).
non_diegetic_music: State whether background music is preserved from the source or absent.
"""

_FALLBACK_BASE_GUIDE = """Describe concrete visual composition, subject actions, camera behavior, lighting, and timing matching the exact visible duration."""


class PromptEnhancementError(RuntimeError):
    """Raised when prompt enhancement or validation fails."""


def has_audio_stream(video_path: str | Path) -> bool:
    """Return True if ``video_path`` contains at least one audio stream."""
    out = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "a",
            "-show_entries",
            "stream=index",
            "-of",
            "csv=p=0",
            str(video_path),
        ],
        text=True,
        timeout=60,
    )
    return bool(out.strip())


def extract_harness_note(plan: dict, review: dict | None = None) -> dict:
    """Extract the compact Stage 1 structural harness note from ``edit_plan.json``."""
    retained = []
    for obj in plan.get("objects", []):
        entry = {
            "id": obj["id"],
            "name": obj["name"],
            "role": obj["role"],
            "relationship": obj["relationship"],
        }
        if obj.get("instruction_excerpt"):
            entry["instruction_excerpt"] = obj["instruction_excerpt"]
        retained.append(entry)

    check_kind_by_event = {}
    for chk in plan.get("alignment_checks", []):
        if chk.get("event") and chk.get("kind"):
            check_kind_by_event.setdefault(chk["event"], chk["kind"])

    cues = []
    if plan.get("events"):
        for ev in sorted(plan["events"], key=lambda e: float(e.get("time", 0.0))):
            item = {
                "cue": ev.get("id", "").replace("_", " "),
                "objects": list(ev.get("objects", [])),
            }
            kind = ev.get("kind") or check_kind_by_event.get(ev.get("id"))
            if kind:
                item["check_kind"] = kind
            cues.append(item)
    else:
        for chk in plan.get("checks", []):
            item = {
                "cue": chk.get("name") or chk.get("label") or "",
                "objects": list(chk.get("objects", [])),
            }
            if chk.get("kind"):
                item["check_kind"] = chk["kind"]
            cues.append(item)

    omitted = list(plan.get("omitted") or plan.get("omitted_from_proxy") or plan.get("omitted_elements") or [])
    if not omitted and isinstance(review, dict):
        omitted = list(review.get("omitted_from_proxy") or [])

    return {
        "retained_objects": retained,
        "event_cues_in_order": cues,
        "omitted_from_proxy": omitted,
    }


def build_asset_manifest(
    *,
    source_audio_present: bool = False,
    reference_kind: str | None = None,
    reference_audio_present: bool = False,
    audio_only_no_visible_condition: bool = False,
    include_proxy: bool = True,
) -> list[dict]:
    """Construct the exact MiniMax-H3 asset tag manifest."""
    manifest: list[dict] = [{"tag": "<Video 1>", "kind": "video", "role": "source_video"}]
    if source_audio_present:
        manifest.append(
            {
                "tag": "<Audio 1>",
                "kind": "audio",
                "role": "original_source_soundtrack",
                "paired_with": "<Video 1>",
            }
        )
    video_reference = reference_kind == "video"
    if reference_kind:
        if reference_kind not in ("image", "video"):
            raise ValueError(f"Unsupported reference_kind: {reference_kind!r}")
        manifest.append(
            {
                "tag": "<Video 2>" if video_reference else "<Picture 1>",
                "kind": reference_kind,
                "role": "official_reference",
            }
        )
    if video_reference and reference_audio_present:
        audio_num = 2 if source_audio_present else 1
        manifest.append(
            {
                "tag": f"<Audio {audio_num}>",
                "kind": "audio",
                "role": "official_reference_soundtrack",
                "paired_with": "<Video 2>",
            }
        )
    if include_proxy:
        role = (
            "neutral_proxy_for_audio_edit"
            if audio_only_no_visible_condition
            else "partial_structural_proxy"
        )
        manifest.append(
            {
                "tag": "<Video 3>" if video_reference else "<Video 2>",
                "kind": "video",
                "role": role,
                "audio_enabled": False,
            }
        )
    return manifest


def load_h3_prompt_guides(
    guides_dir: str | Path | None = None,
    *,
    auto_fetch: bool = False,
) -> dict[str, str]:
    """Load official MiniMax-H3 prompt writing guides from disk, cache, or upstream GitHub."""
    candidates: list[Path] = []
    if guides_dir is not None:
        candidates.append(Path(guides_dir))
    env_dir = os.environ.get("PROXYEDITOR_H3_GUIDES_DIR")
    if env_dir:
        candidates.append(Path(env_dir))
    cache_dir = Path.home() / ".cache/proxyeditor/h3-prompt-writing"
    candidates.append(cache_dir)

    for root in candidates:
        if all((root / rel).is_file() for rel in UPSTREAM_H3_GUIDE_URLS):
            return {
                "skill": (root / "SKILL.md").read_text(encoding="utf-8"),
                "reference_guide": (root / "references/ref-en.txt").read_text(encoding="utf-8"),
                "base_guide": (root / "references/base-en.txt").read_text(encoding="utf-8"),
            }

    if auto_fetch:
        target = Path(guides_dir) if guides_dir is not None else cache_dir
        try:
            loaded: dict[str, str] = {}
            for rel, url in UPSTREAM_H3_GUIDE_URLS.items():
                resp = requests.get(url, timeout=30)
                resp.raise_for_status()
                dest = target / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(resp.text, encoding="utf-8")
                loaded[rel] = resp.text
            return {
                "skill": loaded["SKILL.md"],
                "reference_guide": loaded["references/ref-en.txt"],
                "base_guide": loaded["references/base-en.txt"],
            }
        except Exception:
            pass

    return {
        "skill": _FALLBACK_SKILL,
        "reference_guide": _FALLBACK_REF_GUIDE,
        "base_guide": _FALLBACK_BASE_GUIDE,
    }


def build_proxy_prompt_request(
    case: dict[str, Any],
    *,
    guides_dir: str | Path | None = None,
    auto_fetch: bool = False,
    include_proxy: bool = True,
) -> tuple[str, list[dict]]:
    """Build the exact Stage 1.5 prompt enhancement request text and asset manifest."""
    reference_kind = case.get("reference_kind")
    audio_only = bool(case.get("audio_only_no_visible_condition", False))
    manifest = build_asset_manifest(
        source_audio_present=bool(case.get("source_audio_present", False)),
        reference_kind=reference_kind,
        reference_audio_present=bool(case.get("reference_audio_present", False)),
        audio_only_no_visible_condition=audio_only,
        include_proxy=include_proxy,
    )
    guides = load_h3_prompt_guides(guides_dir, auto_fetch=auto_fetch)
    fps = float(case.get("fps", 24))
    visible_frames = int(case.get("visible_frames") or case.get("source_visible_frames") or 120)
    case_metadata = {
        "id": str(case["id"]),
        "track": str(case.get("track", "general")),
        "category": str(case.get("category_key") or case.get("category") or "general"),
        "source_has_audio": bool(case.get("source_audio_present", False)),
        "visible_output_duration_seconds": visible_frames / fps,
    }

    role_blocks: list[str] = []
    if include_proxy:
        proxy_tag = manifest[-1]["tag"]
        if audio_only:
            proxy_guidance = (
                f"{proxy_tag} is a neutral proxy supplied for this audio-only edit. In retention_analysis, "
                f"identify {proxy_tag} as providing no visual or audio guidance. Preserve the visual action "
                "and appearance in <Video 1> and describe the requested sound edit in the audio sections."
            )
        else:
            proxy_guidance = PROXY_ROLE.replace("<Video 2>", proxy_tag)
        if reference_kind:
            ref_tag = next(a["tag"] for a in manifest if a["role"] == "official_reference")
            proxy_guidance += (
                f"\n\n{ref_tag} is the official reference. Use it for the attribute or action "
                f"requested by the edit instruction and keep its role distinct from {proxy_tag}."
            )
        if case.get("track") == "audio":
            proxy_guidance += (
                "\n\nFor this audio edit, describe the requested sound change and carry over the visual "
                "content of the source unless the edit instruction explicitly requires a visible change."
            )
        role_blocks.append(proxy_guidance)

    harness_block = ""
    if include_proxy and case.get("harness_note"):
        harness_block = (
            "\n\n=== OPTIONAL HARNESS NOTES ABOUT THE PARTIAL PROXY ===\n"
            + json.dumps(case["harness_note"], ensure_ascii=False, indent=2)
        )

    derivation_clause = (
        "Derive the edited description only from the source video, the original editing instruction, "
        "the proxy structure consistent with that instruction, and any official benchmark reference asset supplied in the manifest."
        if include_proxy
        else "Derive the edited description only from the source video, the original editing instruction, "
        "and any official benchmark reference asset supplied in the manifest."
    )

    role_section = ("\n\n" + "\n\n".join(role_blocks)) if role_blocks else ""
    prompt_text = (
        "You are applying the official MiniMax H3 h3-prompt-writing skill to an existing video-editing task.\n\n"
        "Read the official SKILL.md, its full-reference Ref2VA guide, and the base guide supplied below. "
        "Produce the final English H3 Ref2VA prompt for the attached source video and the original editing instruction. "
        "Use the six sections and reference conventions specified by the skill.\n\n"
        "The asset manifest below defines every attached asset and the exact reference label H3 will receive. "
        "<Video 1> is the original source video being edited. If the benchmark provides an additional reference image "
        "or reference video, use it only for the role required by the original benchmark edit instruction; its label is "
        "specified in the manifest. Audio labels are present only for the audio tracks actually supplied to H3. Do not "
        "infer that the source is silent: use the actual source audio when present. Preserve unrelated source audio "
        "unless the original instruction requests changing or removing it. For audio editing, describe the requested "
        "sound or speech edit and preserve unrelated visual content. Do not add a reference asset or refer to a label "
        "that is absent from the manifest.\n\n"
        "=== ATTACHED ASSETS AND H3 REFERENCE LABELS ===\n"
        f"{json.dumps(manifest, ensure_ascii=False, indent=2)}"
        f"{role_section}"
        f"{harness_block}\n\n"
        "Ground source appearance, composition, actions, and timing in the attached video. Preserve the meaning and "
        "scope of the original edit instruction and preserve original text that must appear visibly. Do not invent "
        f"additional requested edits, cuts, actions, camera movements, or style changes. {derivation_clause}\n\n"
        "Describe what happens within the visible output duration. Follow the original edit instruction and describe "
        "the actions in their natural order. Do not extend a short source clip to four seconds simply to match a "
        "generic generation-duration recommendation. Do not turn a static requested framing or background change into "
        "an additional gradual transition unless the original instruction asks for it.\n\n"
        "Return only the final six-section H3 prompt as plain text, without a Markdown code fence, preface, "
        "translation, commentary, or a second alternative. Your returned text will be passed verbatim to H3 without "
        "human editing.\n\n"
        "=== CASE METADATA ===\n"
        f"{json.dumps(case_metadata, ensure_ascii=False, indent=2)}\n\n"
        "=== ORIGINAL BENCHMARK EDIT INSTRUCTION ===\n"
        f"{case['editing_instruction']}\n\n"
        "=== OFFICIAL SKILL.md ===\n"
        f"{guides['skill']}\n\n"
        "=== OFFICIAL FULL-REFERENCE GUIDE ===\n"
        f"{guides['reference_guide']}\n\n"
        "=== OFFICIAL BASE GUIDE ===\n"
        f"{guides['base_guide']}"
    )
    return prompt_text, manifest


def validate_h3_prompt(text: str, manifest: list[dict]) -> dict:
    """Validate that the enhanced prompt has the exact six sections and valid asset tags."""
    sections = tuple(SECTION_PATTERN.findall(text))
    if sections != SECTIONS or not text.lstrip().startswith("subject_definitions:") or "```" in text:
        raise PromptEnhancementError("Expected the six English Ref2VA headings in order as plain text")
    raw_labels = ASSET_PATTERN.findall(text)
    norm = lambda s: re.sub(r"\s+", "", s).lower()
    present = {norm(tag) for tag in raw_labels}
    required = {norm(a["tag"]) for a in manifest if a["kind"] != "audio"}
    allowed = {norm(a["tag"]) for a in manifest}
    if not (required <= present <= allowed):
        raise PromptEnhancementError(
            f"Reference label mismatch: required={sorted(required)}, allowed={sorted(allowed)}, got={sorted(present)}"
        )
    return {
        "sections": list(sections),
        "asset_labels": sorted(set(raw_labels)),
        "characters": len(text),
    }


def _inline_part(path: str | Path, mime_type: str) -> dict:
    data = Path(path).read_bytes()
    return {"inlineData": {"mimeType": mime_type, "data": base64.b64encode(data).decode("ascii")}}


def build_gemini_payload(
    case: dict[str, Any],
    prompt_text: str,
    manifest: list[dict],
    *,
    temperature: float = 0.7,
    max_output_tokens: int = 32768,
) -> dict:
    """Build native Gemini ``generateContent`` JSON payload attaching videos/images inline."""
    parts: list[dict] = [
        {"text": prompt_text},
        {
            "text": "Original source video: <Video 1>. Its actual soundtrack, if present, is described in the asset manifest."
        },
        _inline_part(case["source_path"], "video/mp4"),
    ]
    ref_kind = case.get("reference_kind")
    if ref_kind and case.get("reference_path"):
        ref_tag = next(a["tag"] for a in manifest if a["role"] == "official_reference")
        ref_path = Path(case["reference_path"])
        if ref_kind == "video":
            mime = "video/mp4"
        else:
            mime = "image/png" if ref_path.suffix.lower() == ".png" else "image/jpeg"
        parts.extend(
            [
                {"text": f"Official reference asset: {ref_tag}."},
                _inline_part(ref_path, mime),
            ]
        )
    if case.get("proxy_path") and manifest[-1]["role"] in (
        "partial_structural_proxy",
        "neutral_proxy_for_audio_edit",
    ):
        proxy_tag = manifest[-1]["tag"]
        label = (
            f"Neutral proxy for audio edit: {proxy_tag}. No visual or audio guidance."
            if case.get("audio_only_no_visible_condition")
            else f"Edit-local 3D structural proxy: {proxy_tag}."
        )
        parts.extend([{"text": label}, _inline_part(case["proxy_path"], "video/mp4")])

    return {
        "systemInstruction": {"parts": [{"text": "You are a helpful assistant."}]},
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {
            "temperature": temperature,
            "maxOutputTokens": max_output_tokens,
        },
    }


def enhance_prompt(
    case: dict[str, Any],
    *,
    provider: str = "gemini",
    model: str | None = None,
    api_key: str | None = None,
    base_url: str | None = None,
    guides_dir: str | Path | None = None,
    auto_fetch_guides: bool = True,
    include_proxy: bool = True,
    max_attempts: int = 4,
    timeout: int = 180,
) -> dict:
    """Call Gemini (recommended, native video input) to produce a validated 6-section H3 prompt."""
    prompt_text, manifest = build_proxy_prompt_request(
        case,
        guides_dir=guides_dir,
        auto_fetch=auto_fetch_guides,
        include_proxy=include_proxy,
    )
    if provider != "gemini":
        raise ValueError(
            "Stage 1.5 video prompt enhancement requires native video-capable Gemini API "
            "(provider='gemini') to inspect source and proxy MP4 clips directly."
        )

    key = api_key or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not key:
        raise PromptEnhancementError("Set GEMINI_API_KEY (or pass --api-key) for prompt enhancement.")
    model_name = model or os.environ.get("PROXYEDITOR_ENHANCER_MODEL", "gemini-3.1-pro-preview")
    root = (base_url or os.environ.get("GEMINI_BASE_URL") or "https://generativelanguage.googleapis.com").rstrip("/")
    url = f"{root}/v1beta/models/{model_name}:generateContent"
    payload = build_gemini_payload(case, prompt_text, manifest)
    headers = {"Content-Type": "application/json", "x-goog-api-key": key}

    last_error = "unknown error"
    for attempt in range(1, max_attempts + 1):
        try:
            resp = requests.post(url, json=payload, headers=headers, timeout=timeout)
            if resp.status_code in {408, 425, 429, 500, 502, 503, 504} and attempt < max_attempts:
                time.sleep(min(30, 2**attempt))
                continue
            resp.raise_for_status()
            data = resp.json()
            candidates = data.get("candidates") or []
            if not candidates:
                raise PromptEnhancementError(f"Empty Gemini candidates: {data.get('promptFeedback')}")
            cand = candidates[0]
            parts = cand.get("content", {}).get("parts", [])
            text = "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
            if not text:
                raise PromptEnhancementError(f"Empty response text (finishReason={cand.get('finishReason')})")
            checks = validate_h3_prompt(text, manifest)
            return {
                "status": "passed",
                "model": data.get("modelVersion", model_name),
                "prompt": text,
                "prompt_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                "request_text": prompt_text,
                "manifest": manifest,
                "checks": checks,
                "usage": data.get("usageMetadata"),
                "attempts": attempt,
            }
        except Exception as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            if attempt < max_attempts:
                time.sleep(min(20, 2**attempt))
    raise PromptEnhancementError(f"Prompt enhancement failed after {max_attempts} attempts: {last_error}")
