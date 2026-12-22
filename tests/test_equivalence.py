"""Equivalence, headless render, workflow, curation, and privacy tests for ProxyEditor."""

from __future__ import annotations

import ast
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from proxyeditor.compiler import actor_timeline, chroma_audit, controller, prompts, quality  # noqa: E402
from proxyeditor.curation.pipeline import hash_grouped_split, pair_structural_prompts  # noqa: E402
from proxyeditor.engine.video import HEIGHT, WIDTH, check_video  # noqa: E402
from proxyeditor.stage2.prompt_enhancer import (  # noqa: E402
    PromptEnhancementError,
    SECTIONS,
    build_asset_manifest,
    build_proxy_prompt_request,
    extract_harness_note,
    validate_h3_prompt,
)
from proxyeditor.stage2.render import aligned_h3_frame_count, compute_active_rect  # noqa: E402
from proxyeditor.stage2.workflow import (  # noqa: E402
    DEFAULT_LORA,
    MANUAL_SIGMAS,
    build_base_workflow,
    build_proxyeditor_workflow,
)


class Stage1EquivalenceTests(unittest.TestCase):
    def test_diff_patch_and_review_json(self):
        original = "const a = 1;\nconst b = 2;\nconst c = 3;\n"
        patch = json.dumps({
            "edits": [{"before": "const b = 2;", "after": "const b = 42;"}]
        })
        updated = controller.revised_module(patch, original, focused=True)
        self.assertIn("const b = 42;", updated)
        self.assertIn("const a = 1;", updated)

        plan = {
            "alignment_checks": [
                {"id": "check_1", "kind": "event", "event": "ev_1", "frames": [0, 12], "target": {"state": "ok"}}
            ]
        }
        review_raw = json.dumps({
            "checks": [{"id": "check_1", "passed": True, "observation": "All structural cues align."}],
            "scope_issue": None,
            "scene_integrity": {"passed": True, "observation": "Scene geometry and lighting stay consistent."},
        })
        parsed = controller.review_response(review_raw, plan)
        self.assertEqual(controller.defects(parsed), [])

    def test_store_module_checks_js_syntax(self):
        if not controller._node_binary():
            self.skipTest("node binary not available")
        with tempfile.TemporaryDirectory() as tmp:
            main_js = Path(tmp) / "main.js"
            valid_src = "import { install } from '../vendor/stage_runtime.js';\nexport const ok = Boolean(install);\n"
            controller.store_module(main_js, valid_src)
            self.assertEqual(main_js.read_text(encoding="utf-8"), valid_src)
            with self.assertRaises(ValueError):
                controller.store_module(main_js, "import { install } from '../vendor/stage_runtime.js';\nexport function broken( {")

    def test_quality_guardrails_gaze_and_contact(self):
        cover_face = "Make the man cover his face with his hand instead of looking at his phone."
        for instruction in (
            cover_face,
            "Make her smile rather than looking down.",
            "Replace looking at the screen with a wave.",
            "Change her action from looking at her phone to taking a selfie.",
            "Have her cover her face, replacing her original action of simply looking down.",
        ):
            case = {"original_prompt_en": instruction}
            self.assertNotIn("gaze", quality.required(case))
            self.assertTrue(quality.detailed_action(case))
        for instruction in (
            "She watches the hand operate the machine.",
            "Make the person look down at a phone while walking.",
            "Make him look at the window instead of looking at his phone.",
            "Instead of looking at the phone, look toward the camera.",
            "Switch from looking down to gazing at the camera.",
            "Replace the girl with a woman looking at the camera.",
        ):
            self.assertIn("gaze", quality.required({"original_prompt_en": instruction}))

        contact = {"cover": {"id": "cover", "kind": "contact", "frames": [0, 12, 24]}}
        gaze = {"direction": {"id": "direction", "kind": "gaze", "frames": [0, 24]}}
        with self.assertRaisesRegex(ValueError, "belongs to the removed action"):
            quality.validate_checks(contact | gaze, 24, set(), instruction=cover_face)
        quality.validate_checks(contact, 24, set(), instruction=cover_face)
        quality.validate_checks(gaze, 24, {"gaze"}, instruction="Make him look down at his phone.")
        prompt = prompts.planning(cover_face, 25, [])
        self.assertIn("Use contact or event checks for the visible replacement", prompt)
        self.assertNotIn("Use a gaze check with target.state", prompt)
        self.assertIn("contact", quality.required({"original_prompt_en": "The two friends hug each other."}))
        self.assertTrue(hasattr(actor_timeline, "COMPILED_HEADER"))
        self.assertEqual((WIDTH, HEIGHT), (960, 544))

    def test_scene_scope_alignment_and_clay_video_checks(self):
        if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
            self.skipTest("ffmpeg/ffprobe not available")

        from proxyeditor.engine import alignment, scene_scope

        frames = 22  # 5 + 17*1
        plan = {
            "version": "2.4",
            "objects": [
                {
                    "id": "cube_subject",
                    "name": "sliding cube",
                    "role": "subject",
                    "form": "solid",
                    "person": False,
                    "relationship": "edited",
                    "necessity": "primary edited object moving left to right",
                    "detail": "plain matte cube",
                    "instruction_excerpt": "slide the cube to the right",
                }
            ],
            "events": [
                {
                    "id": "initial_pose",
                    "time": 0.0,
                    "objects": ["cube_subject"],
                    "observation": "cube starts left of center",
                },
                {
                    "id": "shifted_pose",
                    "time": 0.75,
                    "objects": ["cube_subject"],
                    "observation": "cube moves right of center",
                },
            ],
            "alignment_checks": [
                {
                    "id": "check_framing",
                    "kind": "framing",
                    "event": "initial_pose",
                    "frames": [0],
                    "target": {
                        "position": "left of frame center",
                        "scale": "medium foreground block",
                        "crop": "fully visible inside frame",
                    },
                },
                {
                    "id": "check_shift",
                    "kind": "event",
                    "event": "shifted_pose",
                    "frames": [18],
                    "target": {"state": "cube translated cleanly right of center"},
                },
            ],
            "omitted": ["background wall"],
        }
        objects = scene_scope.validate_plan(plan, frames / 24.0)
        self.assertIn("cube_subject", objects)
        self.assertEqual(alignment.alignment_frames(plan, frames), (0, 18))

        # Verify render.py CLI entrypoint imports cleanly
        help_proc = subprocess.run(
            [sys.executable, "-B", str(REPO_ROOT / "proxyeditor/engine/render.py"), "--help"],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertIn("preview", help_proc.stdout)

        # Generate a genuine 22-frame 960x544 24fps neutral gray MP4 and run video + chroma audits
        with tempfile.TemporaryDirectory() as tmp:
            mp4 = Path(tmp) / "clay.mp4"
            subprocess.run(
                [
                    "ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                    "-i", f"color=c=0x808080:s={WIDTH}x{HEIGHT}:r=24:d={frames/24.0:.6f}",
                    "-frames:v", str(frames), "-c:v", "libx264", "-pix_fmt", "yuv420p", str(mp4),
                ],
                check=True,
            )
            check_video(mp4, audio=False, frames=frames)
            chroma = chroma_audit.check_clay_video(mp4, frames, Path(shutil.which("ffmpeg")))
            self.assertLessEqual(chroma["max_chroma_delta"], 2)

    def test_headless_threejs_render_and_scope_audit(self):
        if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
            self.skipTest("ffmpeg/ffprobe not available")
        try:
            import playwright  # noqa: F401
        except ImportError:
            self.skipTest("playwright not installed")

        engine_dir = REPO_ROOT / "proxyeditor/engine"
        compiler_dir = REPO_ROOT / "proxyeditor/compiler"
        frames = 22  # 5 + 17*1
        settings = {
            "width": WIDTH,
            "height": HEIGHT,
            "fps": 24,
            "frames": frames,
            "target_duration": frames / 24.0,
            "target_original_frame_count": frames,
            "active_rect": {"x": 0, "y": 0, "width": WIDTH, "height": HEIGHT},
            "audit_edit_objects": True,
            "allow_empty_audio_scope": False,
        }
        plan = {
            "version": "2.4",
            "objects": [
                {
                    "id": "cube_subject",
                    "name": "sliding cube",
                    "role": "subject",
                    "form": "solid",
                    "person": False,
                    "relationship": "edited",
                    "necessity": "primary edited object moving left to right",
                    "detail": "plain matte cube",
                    "instruction_excerpt": "slide the cube to the right",
                }
            ],
            "events": [
                {
                    "id": "initial_pose",
                    "time": 0.0,
                    "objects": ["cube_subject"],
                    "observation": "cube starts left of center",
                },
                {
                    "id": "shifted_pose",
                    "time": 0.75,
                    "objects": ["cube_subject"],
                    "observation": "cube moves right of center",
                },
            ],
            "alignment_checks": [
                {
                    "id": "check_framing",
                    "kind": "framing",
                    "event": "initial_pose",
                    "frames": [0],
                    "target": {
                        "position": "left of frame center",
                        "scale": "medium foreground block",
                        "crop": "fully visible inside frame",
                    },
                },
                {
                    "id": "check_shift",
                    "kind": "event",
                    "event": "shifted_pose",
                    "frames": [18],
                    "target": {"state": "cube translated cleanly right of center"},
                },
            ],
            "omitted": ["background wall"],
        }
        main_js = """
import * as THREE from '../vendor/three.module.js';
import { install } from '../vendor/stage_runtime.js';

const scene = new THREE.Scene();
scene.background = new THREE.Color(0xc8c8c8);
const camera = new THREE.PerspectiveCamera(45, 960 / 544, 0.1, 100);
camera.position.set(0, 1.5, 5);
camera.lookAt(0, 0.5, 0);

const key = new THREE.DirectionalLight(0xffffff, 1.6);
key.position.set(3, 5, 4);
scene.add(key);
scene.add(new THREE.AmbientLight(0xffffff, 0.55));

const root = new THREE.Group();
root.userData.editObject = 'cube_subject';
const mesh = new THREE.Mesh(
  new THREE.BoxGeometry(1.0, 1.0, 1.0),
  new THREE.MeshStandardMaterial({ color: 0xb8b8b8, roughness: 0.75, metalness: 0.05 })
);
mesh.position.set(-1.0, 0.5, 0);
root.add(mesh);
scene.add(root);

install({
  scene,
  camera,
  update(t, frame) {
    const u = Math.min(1, Math.max(0, frame / 21));
    mesh.position.x = -1.0 + 2.0 * u;
  },
});
"""
        with tempfile.TemporaryDirectory() as tmp:
            scene_dir = Path(tmp) / "scene"
            (scene_dir / "case").mkdir(parents=True)
            (scene_dir / "vendor").mkdir(parents=True)
            (scene_dir / "settings.json").write_text(json.dumps(settings, indent=2), encoding="utf-8")
            (scene_dir / "prompt.json").write_text(json.dumps({"prompt": "slide the cube to the right"}), encoding="utf-8")
            (scene_dir / "edit_plan.json").write_text(json.dumps(plan, indent=2), encoding="utf-8")
            shutil.copyfile(engine_dir / "templates/index.html", scene_dir / "case/index.html")
            (scene_dir / "case/main.js").write_text(main_js, encoding="utf-8")
            for name in ("three.module.js", "LICENSE.threejs"):
                shutil.copyfile(engine_dir / "vendor" / name, scene_dir / "vendor" / name)
            runtime_js = (compiler_dir / "stage_runtime.js").read_text(encoding="utf-8").replace(
                "/* @V3_SETTINGS@ */ null", json.dumps(settings, separators=(",", ":"))
            )
            (scene_dir / "vendor/stage_runtime.js").write_text(runtime_js, encoding="utf-8")
            for js_name in ("actor_timeline.js", "depth_of_field.js", "pose_geometry.js", "surface_geometry.js"):
                shutil.copyfile(compiler_dir / js_name, scene_dir / "vendor" / js_name)

            proc = subprocess.run(
                [sys.executable, "-B", str(engine_dir / "render.py"), "video", "--scene", str(scene_dir)],
                capture_output=True,
                text=True,
                timeout=120,
            )
            if proc.returncode != 0 and (
                "error while loading shared libraries" in proc.stderr
                or "Executable doesn't exist" in proc.stderr
                or "GLIBC_" in proc.stderr
            ):
                self.skipTest("Chromium system shared libraries unavailable in this container")
            self.assertEqual(proc.returncode, 0, f"render.py failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
            out_mp4 = scene_dir / "case/reconstruction.mp4"
            audit_json = scene_dir / "scope-audit.json"
            self.assertTrue(out_mp4.is_file() and out_mp4.stat().st_size > 1000)
            self.assertTrue(audit_json.is_file())
            audit = json.loads(audit_json.read_text(encoding="utf-8"))
            self.assertEqual(audit["max_visible_drawables"].get("cube_subject"), 1)
            check_video(out_mp4, audio=False, frames=frames)
            chroma = chroma_audit.check_clay_video(out_mp4, frames, Path(shutil.which("ffmpeg")))
            self.assertLessEqual(chroma["max_chroma_delta"], 2)


class Stage2WorkflowAndEnhancerTests(unittest.TestCase):
    def test_proxyeditor_workflow_exact_parameters(self):
        wf = build_proxyeditor_workflow(
            source_file="src.mp4",
            proxy_file="proxy.mp4",
            prompt="subject_definitions: ...",
            length=124,
            prefix="demo/out",
            keep_steps=5,
            seed=42,
        )
        self.assertEqual(wf["22"]["class_type"], "LoraLoaderBypassModelOnly")
        self.assertEqual(wf["22"]["inputs"]["lora_name"], DEFAULT_LORA)
        self.assertEqual(wf["22"]["inputs"]["strength_model"], 1.0)
        self.assertEqual(wf["11"]["inputs"]["shift_video"], 12.0)
        self.assertEqual(wf["11"]["inputs"]["shift_audio"], 3.0)
        self.assertEqual(wf["12"]["class_type"], "ProxyEditorEarlyStepGuider")
        self.assertEqual(wf["12"]["inputs"]["keep_steps"], 5)
        self.assertEqual(wf["14"]["inputs"]["sigmas"], MANUAL_SIGMAS)
        self.assertEqual(len(MANUAL_SIGMAS.split(",")), 21)
        # Base branch must NOT encode VAEs and must NOT include proxy ref_video_1
        self.assertNotIn("vae", wf["20"]["inputs"])
        self.assertNotIn("audio_vae", wf["20"]["inputs"])
        self.assertNotIn("ref_videos.ref_video_1", wf["20"]["inputs"])
        # Full branch includes VAEs + source + proxy
        self.assertIn("vae", wf["9"]["inputs"])
        self.assertEqual(wf["9"]["inputs"]["ref_videos.ref_video_0"], ["6", 0])
        self.assertEqual(wf["9"]["inputs"]["ref_videos.ref_video_1"], ["41", 0])

    def test_proxyeditor_workflow_with_reference_image_and_video(self):
        wf_img = build_proxyeditor_workflow(
            source_file="src.mp4",
            proxy_file="proxy.mp4",
            reference_file="ref.png",
            reference_kind="image",
            prompt="test",
            length=107,
        )
        self.assertEqual(wf_img["30"]["class_type"], "LoadImage")
        self.assertEqual(wf_img["9"]["inputs"]["ref_images.ref_image_0"], ["30", 0])
        self.assertEqual(wf_img["20"]["inputs"]["ref_images.ref_image_0"], ["30", 0])
        self.assertEqual(wf_img["9"]["inputs"]["ref_videos.ref_video_1"], ["41", 0])

        wf_vid = build_proxyeditor_workflow(
            source_file="src.mp4",
            proxy_file="proxy.mp4",
            reference_file="ref.mp4",
            reference_kind="video",
            prompt="test",
            length=107,
        )
        self.assertEqual(wf_vid["30"]["class_type"], "LoadVideo")
        self.assertEqual(wf_vid["20"]["inputs"]["ref_videos.ref_video_1"], ["31", 0])
        self.assertEqual(wf_vid["9"]["inputs"]["ref_videos.ref_video_1"], ["31", 0])
        self.assertEqual(wf_vid["9"]["inputs"]["ref_videos.ref_video_2"], ["41", 0])

    def test_base_workflow_structure(self):
        wf = build_base_workflow(source_file="src.mp4", prompt="test", length=107)
        self.assertEqual(wf["12"]["class_type"], "BasicGuider")
        self.assertNotIn("22", wf)
        self.assertNotIn("40", wf)

    def test_comfyui_custom_node_ast_and_mappings(self):
        node_file = REPO_ROOT / "comfyui_nodes/proxyeditor_early_step/__init__.py"
        src = node_file.read_text(encoding="utf-8")
        ast.parse(src)
        self.assertIn('"ProxyEditorEarlyStepGuider"', src)
        self.assertIn('"OmniEditCWMEarlyStepGuider"', src)
        self.assertIn('"ProxyEditorSamplingAudit"', src)

    def test_prompt_enhancer_manifest_and_validator(self):
        manifest = build_asset_manifest(source_audio_present=False, reference_kind="image", include_proxy=True)
        self.assertEqual([m["tag"] for m in manifest], ["<Video 1>", "<Picture 1>", "<Video 2>"])

        plan = {
            "objects": [{"id": "a", "name": "cube", "role": "subject", "relationship": "edited", "instruction_excerpt": "move"}],
            "checks": [{"name": "start", "objects": ["a"], "kind": "framing"}],
            "omitted_from_proxy": ["sky"],
        }
        note = extract_harness_note(plan)
        req, built_manifest = build_proxy_prompt_request({
            "id": "demo_1",
            "track": "reference",
            "category_key": "Ref_Demo",
            "editing_instruction": "Change the cube shape to match <Picture 1>.",
            "reference_kind": "image",
            "visible_frames": 96,
            "fps": 24,
            "harness_note": note,
        })
        self.assertEqual(built_manifest, manifest)
        self.assertIn("=== OPTIONAL HARNESS NOTES ABOUT THE PARTIAL PROXY ===", req)
        self.assertIn("<Picture 1> is the official reference.", req)

        valid_text = "\n".join([
            "subject_definitions: The cube from <Video 1> takes shape from <Picture 1> and motion from <Video 2>.",
            "summary: The cube smoothly shifts right across the scene.",
            "retention_analysis: Retain textures from <Video 1>, geometry from <Picture 1>, motion from <Video 2>.",
            "detailed_description: From 0.0s to 4.0s the cube moves steadily.",
            "overall_soundscape: Quiet ambient room tone.",
            "non_diegetic_music: None.",
        ])
        checked = validate_h3_prompt(valid_text, manifest)
        self.assertEqual(tuple(checked["sections"]), SECTIONS)

        with self.assertRaises(PromptEnhancementError):
            validate_h3_prompt("```text\n" + valid_text + "\n```", manifest)
        with self.assertRaises(PromptEnhancementError):
            validate_h3_prompt(valid_text.replace("<Picture 1>", "the image"), manifest)

    def test_h3_alignment_and_active_rect(self):
        self.assertEqual(aligned_h3_frame_count(5), 5)
        self.assertEqual(aligned_h3_frame_count(96), 107)
        self.assertEqual(aligned_h3_frame_count(120), 124)
        rect_landscape = compute_active_rect({"width": 1280, "height": 720})
        self.assertEqual(rect_landscape["width"], 960)
        rect_portrait = compute_active_rect({"width": 720, "height": 1280})
        self.assertEqual(rect_portrait["height"], 544)
        self.assertLess(rect_portrait["width"], 960)


class CurationAndCLITests(unittest.TestCase):
    def test_hash_grouped_split_zero_leakage(self):
        # Construct 40 rows where rows 0-3 share a chain of source/target hashes
        rows = []
        for i in range(40):
            rows.append({
                "id": f"case_{i:03d}",
                "source_sha256": f"src_{i}",
                "target_sha256": f"tgt_{i}",
            })
        # Link 0-1-2-3 via alternating source/target hash overlap
        rows[1]["source_sha256"] = rows[0]["source_sha256"]
        rows[2]["target_sha256"] = rows[1]["target_sha256"]
        rows[3]["source_sha256"] = rows[2]["source_sha256"]

        with tempfile.TemporaryDirectory() as tmp:
            summary = hash_grouped_split(rows, Path(tmp), val_ratio=0.25, seed=7)
            self.assertEqual(summary["shared_hashes_across_split"], 0)
            self.assertEqual(summary["train_count"] + summary["val_count"], 40)
            train_ids = {json.loads(l)["id"] for l in (Path(tmp) / "train.jsonl").read_text().splitlines()}
            val_ids = {json.loads(l)["id"] for l in (Path(tmp) / "val.jsonl").read_text().splitlines()}
            chain = {"case_000", "case_001", "case_002", "case_003"}
            self.assertTrue(chain <= train_ids or chain <= val_ids)

    def test_curation_prompt_pairing_is_strictly_target_free(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            case_dir = root / "case_01"
            (case_dir / "scene").mkdir(parents=True)
            (case_dir / "scene/edit_plan.json").write_text(
                json.dumps({"objects": [], "checks": [], "omitted_from_proxy": []}), encoding="utf-8"
            )
            seen_payloads = []

            def fake_enhancer(target_free_case: dict):
                seen_payloads.append(dict(target_free_case))
                return {"prompt": "subject_definitions: ok"}

            compiled = [{
                "id": "case_01",
                "status": "passed",
                "case_dir": str(case_dir),
                "source_video": str(root / "missing_src.mp4"),
                "target_video": str(root / "SECRET_TARGET.mp4"),
                "source_condition_video": str(root / "src_cond.mp4"),
                "target_condition_video": str(root / "SECRET_TARGET_COND.mp4"),
                "proxy_video": str(root / "proxy.mp4"),
                "original_prompt_en": "Test edit",
                "target_original_frame_count": 96,
                "target_aligned_frame_count": 107,
            }]
            paired = pair_structural_prompts(
                compiled,
                root / "prompts",
                enhancer_fn=fake_enhancer,
                verify_videos=False,
                concurrency=1,
            )
            self.assertEqual(len(paired), 1)
            self.assertEqual(len(seen_payloads), 1)
            serialized = json.dumps(seen_payloads[0])
            self.assertNotIn("target_video", seen_payloads[0])
            self.assertNotIn("SECRET_TARGET", serialized)

    def test_cli_help_and_download_dry_run(self):
        proc = subprocess.run(
            [sys.executable, str(REPO_ROOT / "scripts/download_models.py"), "--dry-run"],
            capture_output=True,
            text=True,
            check=True,
        )
        plan = json.loads(proc.stdout)
        self.assertEqual(len(plan), 5)
        self.assertEqual(sum(1 for p in plan if p["repo_id"] == "Comfy-Org/MiniMax-H3"), 4)
        self.assertEqual(sum(1 for p in plan if p["repo_id"] == "zyh200727/ProxyEditor"), 1)

        for script in ("run_stage1.py", "run_stage2.py", "run_end2end.py", "run_curation.py"):
            res = subprocess.run(
                [sys.executable, str(REPO_ROOT / "scripts" / script), "--help"],
                capture_output=True,
                text=True,
            )
            self.assertEqual(res.returncode, 0, f"{script} --help failed: {res.stderr}")


class PrivacyAndCleanlinessAuditTests(unittest.TestCase):
    FORBIDDEN_PATTERNS = [
        r"/kling_test",
        r"/ytech_",
        r"/m2v_",
        r"klink\.internal",
        r"\b10\.28\.",
        r"\b10\.80\.",
        r"ppio_novita",
        r"google_sijie",
        r"qiniu",
        r"2987061232",
        r"\bolp_[A-Za-z0-9]{12,}\b",
        r"\bgh[opsu]_[A-Za-z0-9]{16,}\b",
        r"\bhf_[A-Za-z0-9]{20,}\b",
        r"\bzyh1[01]\b",
        r"devbox-aliclound",
    ]

    def test_no_internal_paths_or_secrets_in_release_files(self):
        scan_roots = [
            REPO_ROOT / "proxyeditor",
            REPO_ROOT / "comfyui_nodes",
            REPO_ROOT / "scripts",
            REPO_ROOT / "tests",
            REPO_ROOT / "README.md",
            REPO_ROOT / "THIRD_PARTY_NOTICES.md",
            REPO_ROOT / "pyproject.toml",
            REPO_ROOT / "requirements.txt",
        ]
        regex = re.compile("|".join(self.FORBIDDEN_PATTERNS))
        violations = []
        for root in scan_roots:
            files = [root] if root.is_file() else [p for p in root.rglob("*") if p.is_file()]
            for path in files:
                if "__pycache__" in path.parts or path.name in {"test_equivalence.py", "check_site.py"}:
                    continue
                if path.suffix in {".mp4", ".safetensors", ".pt", ".pth", ".ckpt", ".jsonl"}:
                    violations.append(f"Unexpected media/weight/data artifact in code tree: {path}")
                    continue
                if path.name == "three.module.js":
                    continue
                text = path.read_text(encoding="utf-8", errors="ignore")
                match = regex.search(text)
                if match:
                    violations.append(f"{path.relative_to(REPO_ROOT)}: matched forbidden pattern {match.group(0)!r}")
        self.assertEqual(violations, [], "\n".join(violations))


if __name__ == "__main__":
    unittest.main()
