"""Continuity and gaze checks shared by the plan, renderer and reviewer."""

import re


GAZE = re.compile(
    r"\b(?:look(?:s|ing)?\s+(?:down|up|at|towards?|back\s+at)\b"
    r"|watch(?:es|ing)?\s+(?:the|his|her|their|a|an|as|how|while|him|her|it)\b)",
    re.IGNORECASE,
)
GAZE_MENTION = re.compile(
    GAZE.pattern
    + r"|\b(?:look(?:s|ing)?\s+(?:(?:directly|straight|briefly)\s+)?(?:at|into|ahead|down|up|towards?)"
    r"|(?:gaz(?:e|es|ed|ing)|star(?:e|es|ed|ing))\s+(?:at|into|towards?))\b",
    re.IGNORECASE,
)
CONTACT = re.compile(r"\b(?:kiss(?:es|ed|ing)?|hug(?:s|ged|ging)?|embrac(?:e|es|ed|ing))\b", re.IGNORECASE)

REMOVED_GAZE_PREFIX = re.compile(
    r"\b(?:instead\s+of|rather\s+than|as\s+opposed\s+to|without|no\s+longer|"
    r"not(?!\s+(?:only|just|merely)\b)|stop(?:s|ped|ping)?|avoid(?:s|ed|ing)?|"
    r"(?:remov|replac)(?:e|es|ed|ing)\s+(?:the|his|her|their)\s+"
    r"(?:(?:initial|original|first)\s+)?(?:action|gesture|pose)\s+of)"
    r"\s+(?:(?:him|her|them|still|[\w-]+ly)\s+)*$",
    re.IGNORECASE,
)
REPLACEMENT_SOURCES = (
    re.compile(r"\b(?:chang(?:e|es|ed|ing)|switch(?:es|ed|ing)?|transition(?:s|ed|ing)?)\b"
               r"[^.!?;]*?\bfrom\s+(?P<source>[^.!?;]+?)\s+to\s+", re.IGNORECASE),
    re.compile(r"\breplac(?:e|es|ed|ing)\s+(?P<source>[^.!?;]+?)\s+with\s+", re.IGNORECASE),
)


def removes_gaze(instruction):
    """Recognize when every gaze mentioned belongs to a source action being removed."""
    gazes = list(GAZE_MENTION.finditer(instruction))
    if not gazes:
        return False
    source_spans = [match.span("source") for pattern in REPLACEMENT_SOURCES
                    for match in pattern.finditer(instruction)]
    return all(
        REMOVED_GAZE_PREFIX.search(instruction, 0, gaze.start())
        or any(start <= gaze.start() < end for start, end in source_spans)
        for gaze in gazes
    )


def required(case):
    instruction = case["original_prompt_en"]
    kinds = set()
    if GAZE.search(instruction) and not removes_gaze(instruction):
        kinds.add("gaze")
    if CONTACT.search(instruction):
        kinds.add("contact")
    if case.get("category_key") == "Te_Motion_insertion":
        kinds.add("continuity")
    return kinds


def detailed_action(case):
    instruction = case["original_prompt_en"]
    # Keep original-pixel evidence for the replacement gesture as well.
    return ((case.get("category_key") or "").startswith("Te_Motion_")
            or bool(GAZE.search(instruction) or CONTACT.search(instruction)))


def continuity_frames(frames, last):
    return [frame for frame in frames if frame >= last // 2]


def validate_checks(checks, last, required_kinds, *, instruction=""):
    removed_gaze = removes_gaze(instruction)
    for check in checks.values():
        kind = check["kind"]
        if kind == "gaze" and removed_gaze:
            raise ValueError("The gaze in the instruction belongs to the removed action. "
                             "Use a contact or event check for the requested replacement instead.")
        frames = check["frames"]
        if kind == "gaze" and kind in required_kinds and len(frames) < 2:
            raise ValueError(f"{kind.capitalize()} check {check['id']} needs at least two target frames.")
        if kind == "continuity" and kind in required_kinds:
            if frames[-1] != last or len(continuity_frames(frames, last)) < 2:
                raise ValueError(f"Continuity check {check['id']} needs a second-half frame and the last target frame {last}.")
            if type(check["target"].get("changes")) is not bool:
                raise ValueError(f"Continuity check {check['id']} needs target.changes true for visible pose or position changes, or false for a held state.")
