"""Staged edit-local 3D proxy compiler controller (inference and target-aligned curation)."""

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from decimal import Decimal
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import NamedTemporaryFile

from ..engine.alignment import required_kinds

from . import NAME, VERSION, actor_timeline, prompts, quality


MAX_REPAIRS = 4
MAX_FRAME_REQUESTS = 3
CONCURRENCY = 10
FOCUSED_REPAIR_SPEND = Decimal("0.75")


def _node_binary() -> str:
    configured = os.environ.get("PROXYEDITOR_NODE_BIN")
    if configured:
        return configured
    found = shutil.which("node")
    if not found:
        raise FileNotFoundError("Node.js binary not found on PATH (set PROXYEDITOR_NODE_BIN or install Node.js).")
    return found
JSON_FENCE = re.compile(r"^[ \t]*```json[ \t]*\r?\n(.*?)\r?\n[ \t]*```[ \t]*(?=\r?$)",
                        flags=re.MULTILINE | re.DOTALL | re.IGNORECASE)


class CaseStopped(Exception):
    def __init__(self, status, reason):
        super().__init__(reason)
        self.status = status


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_text())


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
        try:
            json.dump(data, file, ensure_ascii=False, indent=2, allow_nan=False)
            file.write("\n")
            file.flush()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


@dataclass(frozen=True)
class Photo:
    path: Path
    role: str
    frames: tuple[int, ...]

    def receipt(self):
        return {"path": str(self.path), "role": self.role, "frames": list(self.frames),
                "sha256": digest(self.path)}


def response_json(text):
    body = text.strip()
    blocks = JSON_FENCE.findall(body)
    if len(blocks) > 1:
        raise ValueError("Return one JSON object, in at most one JSON code fence.")
    if blocks:
        body = blocks[0]
    elif body.startswith("```") and body.endswith("```"):
        parts = body.split("\n", 1)
        if len(parts) != 2:
            raise ValueError("Put the JSON object on a new line after the opening fence.")
        body = parts[1][:-3].strip()
    result = json.loads(body)
    if not isinstance(result, dict):
        raise ValueError("Return one JSON object.")
    return result


def extract_module(text):
    body = text.strip()
    blocks = re.findall(r"^[ \t]*`{3}([^\r\n]*)\r?\n"
                        r"(.*?)\r?\n[ \t]*`{3}[ \t]*(?=\r?$)", body, re.MULTILINE | re.DOTALL)
    fences = [code for language, code in blocks
              if language.strip().lower() in {"", "js", "javascript", "mjs"}]
    if len(fences) > 1:
        raise ValueError("Return one complete JavaScript module.")
    if fences:
        body = fences[0]
    return body.strip() + "\n"


def revised_module(text, source, focused=False):
    data = None
    try:
        data = response_json(text)
    except (ValueError, IndexError):
        if focused:
            raise ValueError("Return valid exact edits JSON for a focused repair.")
        if text.strip().startswith("{"):
            raise ValueError("Return valid edits JSON or a complete JS code fence.")
    if data is None:
        return extract_module(text)
    edits = data.get("edits")
    if not isinstance(edits, list) or not edits:
        raise ValueError("Provide at least one exact edit.")
    for edit in edits:
        if not isinstance(edit, dict):
            raise ValueError("Each edit must have before and after text.")
        before, after = edit.get("before"), edit.get("after")
        if (not isinstance(before, str) or not before or not isinstance(after, str)
                or source.count(before) != 1):
            raise ValueError("Each before snippet must match exactly once in the stated source.")
        if focused and (before == after or before.strip() == source.strip()):
            raise ValueError("Each focused edit must change a specific part of the module.")
        source = source.replace(before, after, 1)
    return source


def store_module(path, source):
    if "../vendor/stage_runtime.js" not in source:
        raise ValueError("Import install from ../vendor/stage_runtime.js and use it to register your scene.")
    checked = subprocess.run([_node_binary(), "--input-type=module", "--check"], input=source,
                             capture_output=True, text=True, timeout=8)
    if checked.returncode:
        raise ValueError("JavaScript syntax check: " + "\n".join(checked.stderr.splitlines()[:5]))
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
        try:
            file.write(source)
            file.flush()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def validate_admission(plan, instruction):
    """Check each object's declared connection to the requested edit."""
    objects = plan.get("objects")
    if not isinstance(objects, list):
        raise ValueError("Provide the objects array with scope fields for each object.")
    normalized_instruction = " ".join(instruction.casefold().split())
    for obj in objects:
        if not isinstance(obj, dict) or type(obj.get("person")) is not bool:
            raise ValueError("Each object needs a person boolean and its relationship to the edit.")
        name = obj.get("id")
        for field in ("name", "necessity", "detail"):
            value = obj.get(field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"The {field} field of object {name} must be a nonempty string.")
        relationship = obj.get("relationship")
        if relationship not in ("edited", "interaction", "landmark"):
            raise ValueError(f"Give {name} a relationship of edited, interaction or landmark.")
        if relationship == "landmark":
            if obj["person"]:
                raise ValueError(f"Remove {name}. A person used only as a landmark is outside scope.")
            if obj.get("role") != "anchor":
                raise ValueError(f"Use the anchor role and solid form for landmark {name}.")
        quote = obj.get("instruction_excerpt")
        normalized_quote = " ".join(quote.casefold().split()) if isinstance(quote, str) else ""
        if not normalized_quote or normalized_quote not in normalized_instruction:
            raise ValueError(f"Quote the exact edit-instruction phrase that supports retaining {name}.")


def review_response(text, plan):
    data = response_json(text)
    checks = {check["id"]: check for check in plan["alignment_checks"]}
    rows = data.get("checks")
    if not isinstance(rows, list) or len(rows) != len(checks):
        raise ValueError("Report each planned check exactly once.")
    for row in rows:
        if (not isinstance(row, dict) or not isinstance(row.get("id"), str) or row["id"] not in checks
                or type(row.get("passed")) is not bool
                or not isinstance(row.get("observation"), str) or not row["observation"].strip()):
            raise ValueError("Each check needs its id, a boolean passed value and a concrete observation.")
        check = checks.pop(row["id"])
        if not row["passed"]:
            frames = row.get("frames")
            fix = row.get("fix")
            if (not isinstance(frames, list) or not frames
                    or any(type(frame) is not int or frame not in check["frames"] for frame in frames)
                    or len(frames) != len(set(frames))):
                row.pop("frames", None)
            if not isinstance(fix, str) or not fix.strip():
                row.pop("fix", None)
    if "scope_issue" not in data or (data["scope_issue"] is not None and (
            not isinstance(data["scope_issue"], str) or not data["scope_issue"].strip())):
        raise ValueError("Set scope_issue to null or an observed scope problem.")
    integrity = data.get("scene_integrity")
    if (not isinstance(integrity, dict) or type(integrity.get("passed")) is not bool
            or not isinstance(integrity.get("observation"), str) or not integrity["observation"].strip()):
        raise ValueError("Report scene_integrity with passed and a concrete observation.")
    if not integrity["passed"]:
        frames = integrity.get("frames")
        available = {frame for check in plan["alignment_checks"] for frame in check["frames"]}
        if (not isinstance(frames, list) or not frames
                or any(type(frame) is not int or frame not in available for frame in frames)
                or not isinstance(integrity.get("fix"), str) or not integrity["fix"].strip()):
            raise ValueError("A failed scene_integrity needs shown frame IDs and an actionable fix.")
    return data


def defects(review):
    issues = [row for row in review["checks"] if not row["passed"]]
    if review["scope_issue"]:
        issues.append({"scope": review["scope_issue"]})
    if not review["scene_integrity"]["passed"]:
        issues.append({"id": "#scene_integrity", **review["scene_integrity"]})
    return issues


def failed_checks(review):
    return {issue.get("id", "#scope") for issue in defects(review)}


def repair_mode(revision, usd, current, previous):
    if revision < 2 or usd < FOCUSED_REPAIR_SPEND:
        return "ordinary"
    if current is not None and previous is not None and current < previous:
        return "focused"
    if revision == 2 and (current is None or len(current) == 1):
        # Give a single remaining issue or structural error one local correction.
        return "focused"
    return "stop"


class CaseRunner:
    def __init__(self, root, media, runtime, *, inference=False):
        self.root = root
        self.media = media
        self.runtime = runtime
        self.inference = inference
        self.writer = None
        self.observed = set()
        self.marked_targets = set()
        self.zoom = None

    @property
    def timeline_frames(self):
        if self.inference:
            return self.media.timeline_frames
        return self.media.case["target_original_frame_count"]

    def turn(self, stage, prompt, images=(), read_only=False, resume=None):
        path = self.root / "turns" / stage
        request_path = path / "request.json"
        reply_path = path / "reply.json"
        session = resume if read_only else self.writer
        photos = [Photo(img.path, img.role, tuple(img.frames)) for img in images]
        if photos:
            lines = []
            for i, img in enumerate(photos, 1):
                frames = ", ".join(f"{frame} ({frame / 24:.4f} s)" for frame in img.frames)
                lines.append(f"{i}. {img.role}" + (f", frames {frames}" if frames else ""))
            image_list = "\n".join(lines)
            prompt += "\n\nAttached images in order:\n" + image_list
        request = {"stage": stage, "prompt": prompt, "images": [p.receipt() for p in photos],
                   "read_only": read_only, "resume": session}
        if reply_path.is_file():
            if read(request_path) != request:
                raise ValueError(f"Recorded stage inputs changed: {stage}")
            reply = read(reply_path)
        else:
            if request_path.exists():
                raise CaseStopped("interrupted", f"The previous {stage} request has no terminal receipt.")
            write(request_path, request)
            result = self.runtime.invoke(prompt, stage=stage, images=[p.path for p in photos],
                                         resume=session, read_only=read_only)
            reply = {"session_id": result.session_id, "text": result.text,
                     "stop_reason": result.stop_reason}
            write(reply_path, reply)
        if reply["stop_reason"]:
            stop = reply["stop_reason"]
            raise CaseStopped("budget_stopped" if stop == "budget" else "runtime_stopped", f"{stage}: {stop}")
        if not reply["session_id"]:
            raise ValueError(f"No native session ID for {stage}.")
        if not read_only:
            if session and session != reply["session_id"]:
                raise ValueError(f"Writer session changed at {stage}.")
            self.writer = reply["session_id"]
            for img in photos:
                if (img.role.startswith("source_") if self.inference else "target" in img.role.lower()):
                    self.observed.update(img.frames)
                ruler_role = "source_frame_with_coordinate_rulers" if self.inference else "target_frame_with_coordinate_rulers"
                if img.role == ruler_role:
                    self.marked_targets.update(img.frames)
        return reply["text"], reply["session_id"]

    def plan(self):
        info = self.media.case
        count = self.timeline_frames
        required = sorted(required_kinds(info) | quality.required(info))
        initial = self.media.initial() + self.media.overview()
        if self.inference:
            from . import inference_prompts
            plan_prompt = inference_prompts.planning(info, count, required, self.zoom)
        else:
            plan_prompt = prompts.planning(info["original_prompt_en"], count, required, self.zoom)
        text, _ = self.turn("plan", plan_prompt, initial)
        corrections = 0
        requests = 0
        while True:
            try:
                data = response_json(text)
                if "need_frames" not in data:
                    validate_admission(data, info["original_prompt_en"])
                    if self.media.plan.exists():
                        if read(self.media.plan) != data:
                            raise ValueError("Scene plan differs from the plan returned by the Agent.")
                    else:
                        write(self.media.plan, data)
                    try:
                        self.media.validate_plan(self.observed)
                    except (ValueError, TypeError, KeyError) as error:
                        # An invalid plan is never left in the approved scene path.
                        self.media.plan.unlink(missing_ok=True)
                        raise ValueError(str(error)) from error
                    return data
                frames = data["need_frames"]
                if (not isinstance(frames, list) or not 1 <= len(frames) <= 6
                        or any(type(f) is not int or f < 0 or f >= count or f in self.marked_targets for f in frames)
                        or len(set(frames)) != len(frames)):
                    role = "source" if self.inference else "target"
                    raise ValueError(f"Request one to six distinct valid {role} IDs still missing a marked frame.")
                if requests >= MAX_FRAME_REQUESTS:
                    raise CaseStopped("pending_review", "The plan still needs frames after three grouped observations.")
                requests += 1
                followup = (inference_prompts.frame_request() if self.inference else
                            "Inspect these target frames, then submit your plan JSON or one grouped frame request.")
                text, _ = self.turn(f"plan_frames_{requests}", followup,
                                    self.media.planning_targets(sorted(frames)))
            except (ValueError, IndexError, KeyError, TypeError) as error:
                if corrections:
                    raise CaseStopped("pending_review", f"Planning validation: {error}") from error
                corrections += 1
                if self.inference:
                    correction = inference_prompts.correction(error, self.observed, self.marked_targets)
                else:
                    correction = (f"Correct the plan using this validation finding: {error}. "
                                  f"Observed target IDs: {sorted(self.observed)}. "
                                  f"Marked target IDs: {sorted(self.marked_targets)}. "
                                  "Return valid plan JSON or request the missing target frames.\n"
                                  + "\n".join((prompts.OBJECT_FIELDS, prompts.SCOPE_FIELDS,
                                               prompts.TARGET_FIELDS, prompts.ACCEPTANCE_EVENTS,
                                               prompts.PERSON_PLACEMENT, prompts.REVIEW_DETAIL)))
                text, _ = self.turn("plan_correction", correction)

    def author(self, stage, prompt, images=(), original=None, focused=False):
        text, _ = self.turn(stage, prompt, images)
        path = self.media.scene / "case/main.js"
        plan = read(self.media.plan)
        previous_timeline = bool(original and original.startswith(actor_timeline.COMPILED_HEADER))

        def source(response, previous, targeted):
            stripped = response.lstrip()
            if (stripped.startswith("{") or JSON_FENCE.search(response)
                    or re.match(r"```[ \t]*\r?\n\s*\{", stripped)):
                data = response_json(response)
                if "actor_timeline" in data:
                    if targeted and not previous_timeline:
                        raise ValueError("Use exact edits for a focused JavaScript repair")
                    return actor_timeline.compile_module(
                        data["actor_timeline"], plan, self.timeline_frames,
                    )
                if previous_timeline:
                    raise ValueError("Return the complete updated actor_timeline JSON")
            if previous_timeline:
                if targeted:
                    raise ValueError("Return the complete updated actor_timeline JSON")
                return extract_module(response)
            return extract_module(response) if previous is None else revised_module(response, previous, targeted)

        try:
            store_module(path, source(text, original, focused))
        except (ValueError, TypeError) as error:
            if focused:
                raise CaseStopped("pending_review", f"Focused edit rejected: {error}") from error
            format_hint = ("corrected actor_timeline JSON or complete JS module"
                           if actor_timeline.eligible(plan) else "corrected JS module")
            text, _ = self.turn(f"{stage}_code_correction",
                                f"Return the complete {format_hint}. Validation error: {error}")
            store_module(path, source(text, None, False))

    def render(self, label, encoded=False):
        path = self.root / "renders" / f"{label}.json"
        cached = path.is_file()
        if cached:
            images = self.media.existing_review_images(label)
        else:
            images = self.media.encode(label) if encoded else self.media.preview(label)
        result = [Photo(img.path, img.role, tuple(img.frames)) for img in images]
        receipts = [img.receipt() for img in result]
        if not cached:
            write(path, receipts)
        elif receipts != read(path):
            raise ValueError(f"Review attachments changed after staging: {label}")
        return result

    def judge(self, label, images, plan, encoded=False, render=None):
        luma = self.media.luma_advisory(render) if render else None
        if luma:
            write(self.root / "evidence" / f"luma_{render}.json", luma)
            luma = {key: luma[key] for key in ("frame_ids", "sustained_frame_ids",
                                             "coordinate_space", "groups", "boundary_check_ids")}
        if self.inference:
            from . import inference_prompts
            prompt = inference_prompts.review(self.media.case, plan, encoded, self.zoom, luma)
            images = [*self.media.review_context(images[0].frames), *images]
        else:
            prompt = prompts.review(self.media.case["original_prompt_en"], plan, encoded, self.zoom, luma)
        text, session = self.turn(label, prompt, images, read_only=True)
        try:
            decision = review_response(text, plan)
        except (ValueError, IndexError, TypeError) as error:
            text, _ = self.turn(f"{label}_format",
                                "Reformat your existing visual judgment without rejudging the frames. "
                                f"Validation feedback: {error}\n{prompt}",
                                read_only=True, resume=session)
            decision = review_response(text, plan)
        if encoded and render:
            for check in self.media.frozen_motion(render, plan):
                verdict = next(row for row in decision["checks"] if row["id"] == check["id"])
                verdict.update(check)
        write(self.root / "reviews" / f"{label}.json", decision)
        return decision

    def run(self):
        self.zoom = self.media.zoom_reference()
        if self.zoom is not None:
            zoom_receipt = self.root / "evidence/zoom_reference.json"
            if zoom_receipt.exists() and read(zoom_receipt) != self.zoom:
                raise ValueError("Measured zoom reference changed after staging")
            if not zoom_receipt.exists():
                write(zoom_receipt, self.zoom)
        plan = self.plan()
        settings = read(self.media.scene / "settings.json")
        instruction = self.media.case["original_prompt_en"]
        if self.inference:
            from . import inference_prompts
            build_prompt = inference_prompts.build(self.media.case, plan, settings, self.zoom,
                                                   actor_tracks=actor_timeline.eligible(plan))
        else:
            build_prompt = prompts.build(plan, settings, self.zoom,
                                         focus_edit=bool(prompts.FOCUS_EDIT.search(instruction)),
                                         actor_tracks=actor_timeline.eligible(plan),
                                         motion_blur=bool(prompts.MOTION_BLUR_EDIT.search(instruction)))
        self.author("build", build_prompt, self.media.person_targets(plan))
        from .media import RenderError

        previous = None
        best = None
        render_findings = []
        for revision in range(MAX_REPAIRS + 1):
            label = f"encoded_{revision}"
            review_name = f"review_{revision}"
            review = None
            try:
                images = self.render(label, encoded=True)
                render_findings.clear()
                review = self.judge(review_name, images, plan, encoded=True, render=label)
                issues = defects(review)
                if not issues:
                    output = self.media.accept(label)
                    return {"status": "passed", "video": str(output), "video_sha256": digest(output),
                            "repairs": revision, "review": review_name, "review_reused": False}
            except RenderError as error:
                images = ()
                finding = str(error).splitlines()[0]
                prior_findings = [earlier for earlier in render_findings[-2:] if earlier != finding]
                issues = [{"render_error": finding, "previous_render_findings": prior_findings}]
                render_findings.append(finding)
            current = failed_checks(review) if review is not None and images else None
            approved = {row["id"] for row in review["checks"] if row["passed"]} if review else set()
            protected = [{"id": check["id"], "frames": check["frames"]}
                         for check in plan["alignment_checks"] if check["id"] in approved]
            if current and (best is None or len(current) < len(best["failed_checks"])):
                receipt = self.root / "evidence" / label / "receipt.json"
                best = {"render": label, "render_receipt_sha256": digest(receipt),
                        "review": review_name, "failed_checks": sorted(current)}
            pending = {"status": "pending_review", "issues": issues, "best_candidate": best}
            if revision == MAX_REPAIRS:
                return {**pending, "reason": "Unresolved visual discrepancies"}
            spend = Decimal(usage_summary(self.root)["usd"])
            mode = repair_mode(revision, spend, current, previous)
            write(self.root / "repair_progress" / f"revision_{revision}.json",
                  {"current_failed_checks": sorted(current) if current is not None else None,
                   "previous_failed_checks": sorted(previous) if previous is not None else None,
                   "protected_checks": protected, "mode": mode, "successful_request_usd": str(spend),
                   "best_candidate": best})
            if mode == "stop":
                return {**pending, "reason": "Costly repair without demonstrated progress"}
            if current is not None:
                previous = current
            original = (self.media.scene / "case/main.js").read_text()
            focused = mode == "focused"
            try:
                from_timeline = original.startswith(actor_timeline.COMPILED_HEADER)
                if self.inference:
                    repair = inference_prompts.repair(self.media.case, issues, protected, original, focused,
                                                     actor_tracks=from_timeline)
                else:
                    repair = prompts.repair(issues, protected, original, focused, actor_tracks=from_timeline)
                self.author(f"repair_{revision + 1}", repair, images, original, focused=focused)
            except CaseStopped as error:
                if error.status != "pending_review":
                    raise
                return {**pending, "reason": str(error)}


def usage_summary(root):
    path = root / "usage.jsonl"
    receipts = {}
    if path.is_file():
        for line in path.read_text().splitlines():
            row = json.loads(line)
            previous = receipts.setdefault(row["request_id"], row)
            if previous != row:
                raise ValueError("Inconsistent duplicate model usage receipt")
    priced = [row for row in receipts.values() if not row.get("excluded_retry")]
    counts = ("input_tokens", "cached_input_tokens", "cache_write_input_tokens", "output_tokens")
    per_stage = {}
    for stage in sorted({row["stage"] for row in priced}):
        rows = [row for row in priced if row["stage"] == stage]
        per_stage[stage] = {"successful_requests": len(rows), **{
            field: sum(row[field] for row in rows) for field in counts
        }, "usd": str(sum(Decimal(row["usd"]) for row in rows))}
    return {"successful_requests": len(priced),
            **{field: sum(row[field] for row in priced) for field in counts},
            "usd": str(sum(Decimal(row["usd"]) for row in priced)), "stages": per_stage}


def run_case(root, case_or_cohort, case_id, runtime_type, *, inference=False):
    if inference:
        from .inference_media import stage_inference
    else:
        from .media import stage_target_aligned

    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    with (root / "case.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        settled = root / "result.json"
        if settled.exists():
            result = read(settled)
            if result["status"] == "passed" and digest(Path(result["video"])) != result["video_sha256"]:
                raise ValueError("Accepted artifact hash changed.")
            return result
        try:
            media = stage_inference(case_or_cohort, root) if inference else stage_target_aligned(case_or_cohort, root)
            result = CaseRunner(root, media, runtime_type(root, media.scene), inference=inference).run()
        except CaseStopped as error:
            result = {"status": error.status, "reason": str(error)}
        except Exception as error:
            result = {"status": "error", "reason": f"{type(error).__name__}: {error}"}
        try:
            meter = usage_summary(root)
            if meter["successful_requests"] or not (root / "turns").exists():
                result["usage"] = meter
            if "metering_failed" in result.get("reason", ""):
                result["accounting_error"] = "Incomplete successful-response receipts"
        except (ValueError, TypeError, KeyError) as error:
            result["accounting_error"] = str(error)
        result["case_id"] = case_id
        if inference:
            track = case_or_cohort.get("track", "reference" if case_or_cohort.get("reference") else "general")
            result.update(track=track, input_profile="reference" if case_or_cohort.get("reference") else "source_only")
            if result["status"] == "passed":
                review_path = root / "reviews" / f'{result["review"]}.json'
                result.update(plan_sha256=digest(media.plan), review_sha256=digest(review_path),
                              audio_only_no_visible_condition=read(media.plan).get("audio_only_no_visible_condition") is True)
        elif result["status"] == "passed":
            review_path = root / "reviews" / f'{result["review"]}.json'
            result.update(plan_sha256=digest(media.plan), review_sha256=digest(review_path))
        write(settled, result)
        return result


def run_batch(root, cohort, runtime_name, runtime_type, *, concurrency=CONCURRENCY):
    root.mkdir(parents=True, exist_ok=True)
    ids = [str(row["id"]) for row in read(cohort)["cases"]]
    if not ids or len(set(ids)) != len(ids) or any(not cid.isdecimal() for cid in ids):
        raise ValueError("The frozen cohort must identify distinct numeric case IDs.")
    if type(concurrency) is not int or concurrency < 1:
        raise ValueError("Concurrency must be a positive integer.")
    concurrency = min(concurrency, len(ids))
    config = {"version": VERSION, "name": NAME, "runtime": runtime_name, "cases": ids,
              "cohort_sha256": digest(cohort), "concurrency": concurrency,
              "revision": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True,
                                                  cwd=Path(__file__).resolve().parents[1]).strip()}
    manifest = root / "run.json"
    with (root / "batch.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if manifest.is_file() and read(manifest) != config:
            raise ValueError("Existing run has a different revision, cohort, or runtime.")
        write(manifest, config)
        results = {}
        with ThreadPoolExecutor(max_workers=concurrency) as workers:
            active = {workers.submit(run_case, root / cid, cohort, cid, runtime_type): cid for cid in ids}
            for future in as_completed(active):
                cid = active[future]
                try:
                    row = future.result()
                except Exception as error:
                    row = {"case_id": cid, "status": "error", "reason": str(error)}
                results[cid] = row
                usage = row.get("usage", {})
                print(cid, row["status"], usage.get("usd", "unknown"), row.get("reason", ""), flush=True)
        by_case = [results[cid] for cid in ids]
        known = [Decimal(row["usage"]["usd"]) for row in by_case if "usage" in row and "accounting_error" not in row]
        total = sum(known, Decimal("0"))
        write(root / "summary.json", {**config, "results": by_case,
              "passed": sum(row["status"] == "passed" for row in by_case),
              "metered_cases": len(known), "usd": str(total),
              "average_usd": str(total / len(by_case)) if len(known) == len(by_case) else None,
              "cases_under_one_usd": sum(cost < 1 for cost in known)})
