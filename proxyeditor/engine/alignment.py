"""V2.4 target alignment checks and their renderer frame selection."""
import hashlib
import json
import re


TARGET_FIELDS = {
    "framing": ("position", "scale", "crop"),
    "boundary": ("edge", "edited_side", "protected_side"),
    "contact": ("before", "at", "after"),
    "event": ("state",),
    "gaze": ("state",),
    "continuity": ("state",),
}
MAX_REVIEW_FRAMES = 4


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def alignment_checks(plan, target_frames, *, max_frames=MAX_REVIEW_FRAMES):
    """Validate the observations and index them by check id."""
    events = {event["id"] for event in plan["events"]}
    checks = plan.get("alignment_checks")
    if not isinstance(checks, list) or not 1 <= len(checks) <= MAX_REVIEW_FRAMES:
        raise ValueError("Plan one to four target alignment checks before rendering")
    indexed = {}
    all_frames = set()
    for check in checks:
        if not isinstance(check, dict):
            raise ValueError("Each target alignment check must be an object")
        key, kind = check.get("id"), check.get("kind")
        if not _text(key) or not re.fullmatch(r"[a-z][a-z0-9_]*", key) or key in indexed:
            raise ValueError("Give each target alignment check a unique lowercase id")
        if not isinstance(kind, str) or kind not in TARGET_FIELDS:
            raise ValueError(f"Unknown target alignment kind for {key}")
        event = check.get("event")
        if not _text(event) or event not in events:
            raise ValueError(f"Target alignment check {key} must identify its planned event")
        frames = check.get("frames")
        if (not isinstance(frames, list) or not frames
                or any(type(i) is not int or not 0 <= i < target_frames for i in frames)
                or frames != sorted(set(frames))):
            raise ValueError(f"Target alignment check {key} needs increasing original target frame indices")
        if kind == "contact" and len(frames) != 3:
            raise ValueError(f"Contact check {key} needs before, contact and after frames")
        target = check.get("target")
        if not isinstance(target, dict) or not all(_text(target.get(field)) for field in TARGET_FIELDS[kind]):
            raise ValueError(f"Target alignment check {key} needs concrete observations for {TARGET_FIELDS[kind]}")
        indexed[key] = check
        all_frames.update(frames)
    if len(all_frames) > max_frames:
        raise ValueError(f"Reuse the same {max_frames} or fewer target frames across alignment checks")
    return indexed


def alignment_frames(plan, target_frames, *, max_frames=MAX_REVIEW_FRAMES):
    """Return the same compact frame selection for default preview and encoded review."""
    checks = alignment_checks(plan, target_frames, max_frames=max_frames)
    return tuple(sorted({frame for check in checks.values() for frame in check["frames"]}))


def alignment_digest(plan):
    """Identify the frozen alignment checks across actual draft and final comparisons."""
    encoded = json.dumps(plan["alignment_checks"], sort_keys=True, separators=(",", ":"),
                         ensure_ascii=False, allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def required_kinds(case):
    """Identify clear edit types from the frozen category and original instruction."""
    kinds = set()
    if (case.get("category_key") or "").startswith("Te_Camera_"):
        kinds.add("framing")
    prompt = case["original_prompt_en"]
    if re.search(r"\b(?:high[- ]five|toast|holding (?:her|his|their) hand)\b", prompt, re.I):
        kinds.add("contact")
    if re.search(r"\b(?:sky\s+(?:transition|change|turn|darken|brighten)|"
                 r"(?:change|replace|darken|brighten)\s+(?:the\s+)?sky)\b", prompt, re.I):
        kinds.add("boundary")
    return kinds


def verify_alignment(plan, case, result, sheet_frames):
    """Bind every recorded alignment review to actual matched frame inspections."""
    checks = alignment_checks(plan, case["target_original_frame_count"])
    missing = required_kinds(case) - {check["kind"] for check in checks.values()}
    if missing:
        raise ValueError(f"Missing target alignment kinds {sorted(missing)}")
    reviews = result.get("alignment_review")
    if not isinstance(reviews, list) or len(reviews) != len(checks):
        raise ValueError("Record a draft and encoded alignment verdict for every planned check")
    repairs = {entry["preview"]: entry for entry in result["refinement_passes"]}
    seen = set()
    for review in reviews:
        key = review.get("check") if isinstance(review, dict) else None
        if not _text(key) or key not in checks or key in seen:
            raise ValueError("Each alignment review must identify a distinct planned check")
        seen.add(key)
        check = checks[key]
        frames = set(check["frames"])
        for stage, sheet in (("draft", "draft.png"), ("encoded", "encoded.png")):
            status = review.get(f"{stage}_status")
            if status not in ("aligned", "mismatch") or not _text(review.get(f"{stage}_observation")):
                raise ValueError(f"Record the visual {stage} verdict for alignment check {key}")
            if not frames <= sheet_frames[sheet]:
                raise ValueError(f"{sheet} was not compared at all planned target frames for {key}")
        repair = review.get("repair")
        if repair is not None:
            if (not _text(repair) or repair not in repairs or repairs[repair]["event"] != check["event"]
                    or frames.isdisjoint(sheet_frames[repair])):
                raise ValueError(f"Alignment repair for {key} must address its event with rechecked frames")
        if review["draft_status"] == "mismatch" and review["encoded_status"] == "aligned" and repair is None:
            raise ValueError(f"Record the reviewed repair that resolved the alignment issue for {key}")
    return {
        "checks": list(checks.values()),
        "reviews": reviews,
        "remaining_mismatches": [entry["check"] for entry in reviews if entry["encoded_status"] == "mismatch"],
    }
