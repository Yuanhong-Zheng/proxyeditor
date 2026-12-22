"""V3.29 stage prompts for benchmark inference using prospective edit evidence."""

import json

from . import MAX_ALIGNMENT_FRAMES, prompts, quality


SCHEMA = f"""Return a single JSON object with objects, events, omitted, alignment_checks and person_placement.
objects: role is "subject" or "anchor". form is "solid", "articulated" or "assembly". Every anchor is
solid. A solid is one plain shaded mesh, without textures, vertex colors, material arrays or wireframe.
Give separately manipulated props separate IDs. Use articulated or assembly when one mesh is insufficient.
{prompts.OBJECT_FIELDS}
{prompts.SCOPE_FIELDS}
events: {{id, time, observation, objects, acceptance_check}}. IDs are lowercase snake case. Use
received SOURCE frame IDs for every event time. For frame F, time is F / 24 seconds. observation
describes the intended visible output state. For each decisive requested phase set acceptance_check to
the ID of a check that includes its frame. Use null for supporting events. Refer to admitted object IDs.
Every admitted object needs an event.
omitted: an array of short strings naming source elements deliberately excluded from the condition.
alignment_checks: {{id, event, kind, frames, target}}. event must identify an event above. Use one to four
checks with at most {MAX_ALIGNMENT_FRAMES} distinct output frame IDs across them. Use IDs available in
received SOURCE evidence. Each contact check uses exactly three increasing IDs for before, at and after.
{prompts.TARGET_FIELDS}
The nested key "target" is the schema name for the intended output. Its text describes how the requested
state should appear at the selected output frames. If helpful, add concise source_observation and
reference_guidance strings alongside it to distinguish evidence from the planned result.
person_placement: for retained upright people with readable geometry, place one to three decisive frames
per person as {{person_id, frame, x, head_top_y, lower:{{kind,y}}}}. Use the plan's object ID and kind "feet"
or "waist". Positions are proposed full-frame fractions: estimate unchanged geometry from SOURCE and
apply the planned edit to any changed geometry. Read x on the lower ruler and y on the left ruler. Use a
ruler-marked SOURCE frame at the same ID and choose an ID already used in a planned check. Place x at
the lower landmark's center. Use actual anatomical landmarks. Use [] when placement landmarks are not
readable or not needed.
review_detail (optional): select up to three distinct check frames for close inspection of the candidate.
Each entry is {{check, frame, box}}, with a check ID, one of its frame IDs, and a fractional
box [left, top, right, bottom] within 0–1 on the full output frame. Place it around the intended output
detail with context to see the relationship (e.g. both hands). Omit it if whole-frame evidence suffices.
"""


def _inputs(case):
    lines = [f"Original edit instruction: {case['original_prompt_en']}",
             "SOURCE images show the unedited clip. Use them to identify relevant subjects, colors, "
             "framing and motion that the edit preserves, and to locate the requested change."]
    if case.get("reference"):
        lines.append("REFERENCE is the official benchmark example for the requested attribute or action. "
                     "For a video, read its own labelled time axis to infer the requested motion or behavior. "
                     "Transfer only what the instruction calls for, with the source scene and output clock as "
                     "the basis for staging. Use reference framing or timing only when the instruction requests it.")
    return "\n".join(lines)


def _audio(case):
    if case.get("track") != "audio":
        return ""
    return """For Audio, a visible cue is useful only when it helps express the requested edit, such as
readable mouth motion for lip timing, a visible sound-making action, or an explicitly added or removed
object. Use a normal scope for such visual changes, following the instruction. A removed object stays
absent. Keep an essential visual anchor when it identifies the removal. Invisible dialogue, music or
ambient sound has no object, effects graphic or subtitles in the white model. When no visual condition
would help this audio edit, set audio_only_no_visible_condition to true and objects to []. Include an
event with objects: [] and link its acceptance_check to one event check whose target.state describes
an opaque neutral frame and absence of visible additions. Visual evidence cannot establish the success
of the audio itself.
"""


def planning(case, count, required, zoom=None):
    instruction = case["original_prompt_en"]
    cues = []
    if "gaze" in required:
        cues.append("Give the gaze check at least two frames. Judge a readable face or chin direction toward "
                    "the instructed object or direction. Use timing phases that matter to the gesture.")
    elif quality.removes_gaze(instruction):
        cues.append("The mentioned gaze belongs to the action being removed. Use a contact or event check "
                    "for the replacement instead of a standalone gaze check for the old action.")
    if "continuity" in required:
        cues.append("In a continuity check include the last frame and an earlier frame in the second half. "
                    "Set target.changes to a boolean for intended continued movement versus an intended held "
                    "pose. Preserve source motion on each side of an inserted action when compatible with the edit.")
    if prompts.FOCUS_EDIT.search(instruction):
        cues.append("For a focus edit, define which subject edges should be sharp and how the focal plane changes.")
    if prompts.MOTION_BLUR_EDIT.search(instruction):
        cues.append("Represent requested motion blur through the moving object and its exposure, without a separate blur ID.")
    checks = ", ".join(required) or "whichever check kinds express the requested edit"
    specifics = "\n".join(cues)
    return f"""Plan a sparse, colored procedural white model of the requested edited scene.
{_inputs(case)}
There is no edited video among the inputs. Infer the edited output from the instruction and supplied
evidence. Plan on the 24 fps source/output clock, with frame IDs 0 through {count - 1}.
Describe absolute edits as present from frame 0 unless the instruction calls for a transition. For motion
changes use the source behavior and the requested relative change, preserving explicit order, contact,
synchrony and follow-through. Use approximate phases when the instruction gives no exact timing. Include
a decisive interior frame when the action changes. Keep each output frame as one scene from one camera.
Render only the edited elements, necessary interaction partners and essential framing or boundary cues.
For a removal, keep the removed object absent and use an essential local boundary or surface to convey
where the edit applies. For global appearance edits use a few relevant surfaces and matte colors or
lighting when useful. Favor readable shapes and pose over fine texture, clutter and irrelevant people.
Keep exact phrases from the instruction for scope. If an instruction mentions an asset that was not
supplied, use any explicitly requested visible trait and omit details that depend on the missing asset.
{_audio(case)}
{frame_request()}
{SCHEMA}
Check kinds required by the controller: {checks}.
{specifics}
Return JSON only."""


def frame_request():
    return ('Inspect the received SOURCE evidence. If you need more SOURCE frames to locate or time the edit, '
            'return only {"need_frames":[frame IDs]} with one to six distinct IDs not yet shown with rulers. '
            'Otherwise return the output plan JSON. A frame request cannot retrieve an edited output frame.')


def correction(error, observed, marked):
    return (f"Correct the plan validation finding: {error}\n"
            f"Received SOURCE frame IDs: {sorted(observed)}. Ruler-marked SOURCE IDs: {sorted(marked)}.\n"
            "In validation messages, target IDs refer to the requested output clock, and target fields refer "
            "to planned expectations. Source and any official reference remain the input evidence.\n"
            f"{frame_request()}\n{SCHEMA}")


def build(case, plan, settings, zoom=None, actor_tracks=False):
    audio_only = plan.get("audio_only_no_visible_condition") is True
    setup = {key: settings[key] for key in ("width", "height", "fps", "frames", "active_rect")}
    last = settings["target_original_frame_count"] - 1
    geometry = []
    if prompts.FOCUS_EDIT.search(case["original_prompt_en"]):
        geometry.append(prompts.FOCUS_GEOMETRY)
    if prompts.MOTION_BLUR_EDIT.search(case["original_prompt_en"]):
        geometry.append("For motion blur, animate the physical geometry continuously at fractional frames and pass "
                        "motionBlur:{shutterFraction:0.5} to install. Keep stationary geometry sharp.")
    if any(not obj["person"] and obj["form"] in ("assembly", "articulated") for obj in plan["objects"]):
        geometry.append(prompts.SURFACE_GEOMETRY)
    if any(obj["person"] for obj in plan["objects"]):
        geometry.append(PERSON_GEOMETRY)
    extra = "\n".join(geometry)
    result_format = "Return the complete JS module as a single JavaScript code fence."
    if actor_tracks:
        timeline = prompts.ACTOR_TIMELINE.replace("Use the observed person_placement", "Use the planned person_placement")
        timeline = timeline.replace("shared contact in the target", "planned shared contact")
        result_format += f"\n{timeline}\nFor suitable stock geometry, you may instead return the actor_timeline JSON."
    if audio_only:
        extra = ("Make an empty Three.js scene with an opaque matte gray background and a PerspectiveCamera. "
                 "Install it with a no-op update. Keep it uniform throughout, with no mesh, audio or graphics.")
    return f"""Author the requested edited white model from the frozen plan.
{_inputs(case)}
Frozen plan: {prompts.compact(plan)}
Render settings: {prompts.compact(setup)}. Author keys from frame 0 through {last} only.
The controller handles trailing frames. Use intended output positions and timings from the plan, and use
the previously supplied SOURCE and any official REFERENCE for the attributes they support.
Import * as THREE from '../vendor/three.module.js'. The '../vendor/stage_runtime.js' module provides
install, worldAt, placeSegment, sampleTrack, fitScreenHeight and placeChain. Create a scene and a
PerspectiveCamera, then call install({{scene, camera, update}}) during module evaluation. update(t, frame)
is deterministic and sets all moving parts in any seek order. Sample tracks with ascending keys.
worldAt(camera, x, y, depth) uses full-frame fractions with y increasing downward and positive view-axis
depth. Place the camera before projection. Fit actors using the visible top and lower landmark at the
same depth. The installed viewport accounts for the active rectangle and letterbox.
Tag every drawable or its nearest group with userData.editObject set to a frozen object ID. Honor scope,
the solid mesh rule and the single live camera view. Use opaque matte colors and only procedural geometry.
Match retained source colors, shapes and trajectories unless the instruction or official reference asks
for a change. Preserve key action phases and later motion, even after contact breaks. Set touching parts
from the same 3D endpoint. Keep limbs, hair, clothing and held objects attached to the correct local rig.
{extra}
Keep the module concise. {result_format}"""


PERSON_GEOMETRY = """For stock standing people, createUprightPerson(scene, {id,gray,colors,faceDirection})
and createContactProp(scene, {id,kind,gray,color,metricHeight}) are in '../vendor/pose_geometry.js'.
Use packed RGB color values. Fit the actor with person.fit(camera,{x,top,bottom,depth,lowerLandmark},yaw,pitch).
Use "waist" or "feet" for lowerLandmark. Yaw and pitch use radians. Positive pitch tips the head down.
When gaze matters, set faceDirection:true and use person.lookAtFace(worldPoint) or person.setHeadAngles(yaw,pitch)
after fitting. Keep gaze and neck readable. person.walk(cycles,{stride,lift}) poses a gait in body-height
units. Link arm and prop with person.poseArm(side,elbowWorld,gripWorld) or person.hold(side,prop,
{at:"backRim",target:person.anchor("mouth"),viaElbow:elbowWorld,rotation}). Use reachable limbs and match
contacts by sharing world positions. Custom poses can use placeChain with overlapping connected meshes.
"""


def review(case, plan, encoded, zoom=None, luma=None):
    candidate = "encoded white model" if encoded else "white model preview"
    reviewed_plan = {key: plan[key] for key in ("objects", "events", "alignment_checks", "person_placement")
                     if key in plan}
    if plan.get("audio_only_no_visible_condition"):
        reviewed_plan["audio_only_no_visible_condition"] = True
    return f"""Independently inspect the {candidate} for the requested edit.
{_inputs(case)}
The source and candidate panels are separate attachments. SOURCE panels are unedited evidence;
candidate_sheet shows the rendered output at the labelled frame IDs. candidate_native_pixel_detail, if
attached, is a crop of the candidate at that frame. The official REFERENCE, if supplied, has its own role.
The plan's target fields are expected output states. They cannot establish what the candidate actually shows.
Use the instruction to decide the output requirements and report concrete candidate evidence for each
planned check. Compare relevant unchanged motion, placement and colors with SOURCE. Verify any requested
transferred attribute against REFERENCE when available. Respect approximate timing when the required
ordering and interaction are clear and no exact timing is given. Inspect decisive action states, later
continuity, the intended participant count and visible contact or gaze as applicable. Simplified materials,
omitted scenery and empty areas are acceptable when the requested visual edit is legible.
{_audio(case)}
For a neutral audio-only plan, check the candidate has an opaque neutral scene without invented visible
changes. For other plans, flag unnecessary visible geometry under scope_issue. Across all shown frames,
check one scene view, connected heads and limbs, fitted clothes and hair, and props attached when held.
Recheck the other supplied frames before alleging a material crop, scale or connection error.
Plan to inspect: {prompts.compact(reviewed_plan)}
Return only JSON with checks, scope_issue, and scene_integrity. Report every check ID exactly once.
Each check is {{"id":"check id","passed":true,"observation":"visible output evidence with frame ID"}}.
For a failed check add "frames" as a nonempty list of the failed IDs from that check and "fix" as a
specific visual correction. Set scope_issue to null or an actionable description of excess geometry.
scene_integrity is {{"passed":true,"observation":"visible evidence"}}. If false, include "frames" with
shown frame IDs from the checks and "fix" with a concrete repair."""


def repair(case, notes, protected, source, focused=False, actor_tracks=False):
    intro = f"""Correct the reported defects in the requested edited scene.
{_inputs(case)}
The attached candidate sheet and candidate details show the current render. The prior SOURCE and any
official REFERENCE support the edit requirements. Use reported frame IDs on the output clock. Preserve
the frozen scope, the approved check frames, and any good fixes for earlier render findings.
Findings: {prompts.compact(notes)}
Approved checks: {prompts.compact(protected)}
"""
    if actor_tracks:
        previous, _ = json.JSONDecoder().raw_decode(source.split("const spec = ", 1)[1])
        alternative = "" if focused else " For a structural change, a complete JavaScript code fence is also valid."
        return (intro + "Return the complete actor_timeline JSON with only the needed changes. Keep the existing "
                "IDs. Use radians and keep contacts physically attached." + alternative
                + f"\nCurrent actor_timeline: {prompts.compact(previous)}")
    alternative = "" if focused else " For a structural change, a complete JavaScript code fence is also valid."
    return (intro + 'Reply with JSON {"edits":[{"before":"unique exact substring","after":"replacement"}]}. '
            "The controller applies these exact edits sequentially." + alternative + f"\nCurrent module:\n{source}")
