"""Stage instructions for target-aligned edit-local 3D proxy compilation."""

import json
import re

from . import MAX_ALIGNMENT_FRAMES, quality


SCOPE_FIELDS = """Each object has person (boolean), relationship and instruction_excerpt.
Use relationship "edited" when the object's visible action, framing or appearance is requested,
"interaction" for a necessary interaction partner or surface, or "landmark" for an essential
framing or boundary cue. People cannot be landmarks. A landmark must be an anchor.
Quote the shortest exact phrase from the original instruction that justifies the object.
Omit unchanged people and scenery that merely provide scale, context or surface detail."""


OBJECT_FIELDS = """Each object has id, name, role, form, necessity and detail. id is lower_snake_case.
name, necessity and detail are nonempty strings. Necessity describes what visible evidence is lost
if the object is removed. Detail describes simple geometry and any important visible material colors.
Example object for an instruction about pressing a pedal:
{"id":"pedal","name":"pedal","role":"subject","form":"solid","necessity":"Shows what gets pressed",
"detail":"One beveled block","person":false,"relationship":"edited","instruction_excerpt":"press the pedal"}"""


TARGET_FIELDS = """Use the exact nested target keys for each check kind:
  "kind":"framing", "target":{"position":"subject at ...", "scale":"height ...", "crop":"cut at ..."}
  "kind":"boundary", "target":{"edge":"edge near ...", "edited_side":"...", "protected_side":"..."}
  "kind":"contact", "target":{"before":"...", "at":"...", "after":"..."}
  "kind":"event" or "gaze", "target":{"state":"observable expectation"}
  "kind":"continuity", "target":{"state":"later visible states", "changes":true}
A contact check uses exactly three ascending frame IDs. Use gaze and continuity when
specifically requested below. Use event checks to describe other state changes.
Observation values are concrete nonempty strings. The changes value is a boolean."""


ACCEPTANCE_EVENTS = f"""Each event has acceptance_check. For a phase required by the edit,
set it to the ID of an alignment check that includes that event's exact frame. Use null
for supporting observations. Put each distinct requested action or change on the review
timeline, including the held or released state when it matters. A framing check alone
does not cover a requested action. Use at most four checks sharing at most
{MAX_ALIGNMENT_FRAMES} received target frame IDs. Use four or fewer frames when they cover the edit."""


PERSON_PLACEMENT = """person_placement: for each retained upright person with readable landmarks,
record one to three decisive reviewed frames as {person_id, frame, x, head_top_y, lower:{kind,y}}.
person_id is that person's existing ID from objects, repeated at every placement for that person.
Example for approved object walker: {"person_id":"walker","frame":0,"x":0.65,"head_top_y":0.67,
"lower":{"kind":"feet","y":0.96}}.
x is the horizontal center at the lower landmark. Coordinates are fractions of the full
encoded frame. Use lower.kind "feet" for visible soles or "waist" for the actual waist
when the feet are cropped or occluded. Put the lower landmark at the y visible in the
target. A crop edge alone does not locate either anatomical point. Use the same lower
landmark across a track when practical. Leave this array empty when the landmarks are hidden."""


REVIEW_DETAIL = """review_detail (optional): choose up to three distinct frames already used by the
checks where a small detail decides the edit, such as hand or prop contact, gaze, an expression or
a small moving part. Each entry is {check, frame, box}, where check is the linked check ID and box
is [left, top, right, bottom] in 0–1 fractions of the full encoded canvas. Include enough surroundings
to see the relevant relationship, such as both hands or both the face and the phone. The comparison
will crop that exact region in both videos at the same frame. Omit this array when no close-up is needed."""


ACTOR_TIMELINE = """Use the compiled format for a shot expressible with standing actors,
hand-held props, and simple rectangular landmarks. Return {"actor_timeline":{...}}.
Inside actor_timeline use these arrays, with exactly the corresponding approved IDs:
  actors: {id,gray,lowerLandmark,keys}, keys are [[frame,[x,top,bottom,depth,yaw,pitch]],...].
    Optional colors:{skin,top,bottom,hair} uses "#RRGGBB" strings for observed skin, clothing and hair cap.
    Use the observed person_placement. lowerLandmark is "feet" or "waist". Optional
    gait is {cycles,stride,lift}; cycles over the track, stride and lift in body-height units.
    Yaw and pitch use radians. Yaw is between -π and π and positive faces screen right.
    Pitch is between -π/2 and π/2 and positive tips the head down; .35 radians is about 20 degrees.
    Consecutive yaw keys interpolate along the shortest rotation. Add a key if a turn needs more than π.
  props: {id,kind,gray,actor,side,size,keys}. kind is "phone", "stemGlass" or "tumbler".
    Set optional color to a "#RRGGBB" string for a visibly colored prop.
    actor is the owner ID, side is the anatomical "left" or "right", size is [x,top,bottom,depth]
    at the prop's observed visible height. The renderer holds that physical size through the clip.
    A key has {frame,mode,elbow}; elbow is [x,y,depth]. With mode "grip", add point:[x,y,depth]
    at the hand. "mouth" holds a vessel's rim at the actual owner's mouth. Body front is +Z.
    Give a visible prop a closer depth than the body surface when it is held in front.
    An optional rotation:[x,y,z] in radians controls the vessel tilt on grip or mouth keys.
    Add a key at each observed transition and repeat the same mode over a held phase.
  clinks: [{id,left,right,point}]. Optional. left/right reference the screen-left/right prop IDs.
    point:[x,y,depth] is the shared contact in the target. Include {frame,mode:"clink",clink:id,elbow}
    in both vessel tracks at matching frame IDs. Omit rotation in clink keys; the renderer
    uses a common orientation. The opposite rims meet and the vessels remain separate.
  anchors: [{id,gray,box:[left,top,right,bottom,depth,thickness]}] for approved rectangular landmarks.
    An anchor may have optional color in "#RRGGBB" form.
    Omit this array if the plan has no anchors. Optional fov in degrees and background grayscale integer.
These coordinates are full encoded-frame fractions; depth and thickness are positive world units.
Use ascending original frame IDs and equal-length track vectors. Grays are integers 0–255.
Use a complete JS module when the stock actors or rectangles cannot express the actual shot.
"""


FOCUS_EDIT = re.compile(
    r"\b(?:(?:shift|switch|rack|adjust|move|pull|change)\s+(?:the\s+)?(?:camera\s+)?focus"
    r"|depth[- ]of[- ]field|defocus(?:ed|ing)?|out of focus)\b", re.IGNORECASE,
)
MOTION_BLUR_EDIT = re.compile(r"\bmotion[ -]blur\b", re.IGNORECASE)


FOCUS_GEOMETRY = """For a requested focal-plane change use the trusted thin-lens renderer:
  install({scene, camera, update, depthOfField:{apertureRadius}});
In update, set camera.focus to the positive camera-axis depth of the sharp subject,
using the same depth units as worldAt. Put objects to be softened at different depths.
apertureRadius is a positive radius in world units. For example, at depth 4 in focus
and depth 7 in the background, radius 0.20 gives visible softening in a 544-pixel-tall
active frame at 45-degree vertical FOV. Set the positive radius for the actual geometry.
Check the required framing after placing geometry at each depth.
"""


MOTION_BLUR_GEOMETRY = """For the requested motion blur, animate the actual moving geometry and use:
  install({scene, camera, update, motionBlur:{shutterFraction:0.5}});
The renderer integrates motion over that fraction of one 24 fps frame. Keep update(t, frame)
continuous for fractional frames and preserve the observed rotation speed changes. Use actual
seat and cable shapes or the corresponding moving objects. The exposure forms their local
trails and leaves stationary geometry sharp. Adjust shutterFraction between 0 and 1 to match.
"""


POSE_GEOMETRY = """For a simple upright adult pose, createUprightPerson and createContactProp in
../vendor/pose_geometry.js are optional shortcuts. Choose sizes, positions and timing from the actual
target. For a recumbent pose, use fitted local actor geometry and placeChain.
createUprightPerson(scene, {id, gray, armLengthScale, legLengthScale}) returns an already
tagged Three.js group. .root and .group refer to that same group.
Use optional colors:{skin,top,bottom,hair} with packed RGB hex values for skin, clothing and a fitted hair cap.
The two optional length scales are fixed across the clip and range from 1 to 1.2.
In each update call
person.fit(camera, {x, top, bottom, depth, lowerLandmark}, yaw, pitch) with full-frame fractions.
Use a packed equal-RGB hex value such as 0xaaaaaa for gray in JavaScript.
Use validated placement coordinates when available: top=head_top_y, bottom=lower.y,
lowerLandmark=lower.kind. Default lowerLandmark is "feet"; use "waist" for a waist coordinate.
Offscreen bounds are allowed. The local front is +Z. Query person.anchor("mouth") or person.anchor("waistBack")
for an actual world position. person.reach("left" or "right", worldGrip, optionalWorldElbow)
connects that arm to the given point. Optional person.plant(side, ankle, kneeHint) poses a leg.
When gaze matters, pass faceDirection:true to createUprightPerson. After fit and prop placement,
person.lookAtFace(worldTarget) rotates the head locally toward the actual target point.
Use prop.anchor("screen") for a phone and check the projected direction against the color target.
If the projection needs a visible profile or three-quarter view, set the observed local yaw and pitch
with person.setHeadAngles(yaw, pitch) after fit, in radians. Positive pitch lowers the nose.
Keep the nose and eyes readable at the observed head-to-body scale. Use the fitted hair cap or
person.attachToHead(mesh) for custom hair on the head surface in local unit-sphere coordinates.
For walking, use person.walk(cycles, {stride, lift}) after fit. It poses reachable feet
in body-height units, with optional lift bounded at 0.10. The fit track controls screen translation.
plantNear allows a tiny foot endpoint correction. Leave an unedited arm at its default
pose or use settleArm for a small correction to its free endpoint.
createContactProp(scene, {id, kind: "stemGlass", "tumbler" or "phone", gray, color, metricHeight})
returns one already-added tagged mesh with .snap and .anchor. .mesh refers to the same mesh.
Use optional color as a packed RGB hex value for a visibly colored prop.
Set metricHeight from the visible prop height, using the distance between two points
projected with worldAt at the prop's depth. With rotation a unit quaternion,
  person.hold(side, prop, {at: "backRim", target: person.anchor("mouth"), rotation});
An omitted rotation preserves the prop's current orientation.
For an ordinary grip, use at:"grip" with a reachable wrist target. nearGrip:true can
adjust an ordinary grip slightly while keeping the prop in the hand. The returned exact
field reports whether the requested endpoint was reached.
Choose the rim edge nearest the face and the anatomical arm that can reach it without
crossing the torso. To hold a lowered prop, snap its grip to the chosen reachable wrist.
For a shared handhold give both figures the same worldGrip. For other motion or poses,
author joints and meshes directly. Use the frozen plan's IDs and target-based colors.
"""


PARTNER_GEOMETRY = """Fit the two actors independently using their observed placement,
crop, scale and head direction. For simple standing figures import
createUprightPerson and createContactProp from ../vendor/pose_geometry.js:
  const person = createUprightPerson(scene, {id, gray:0xaaaaaa});
  const glass = createContactProp(scene, {id:glassId, kind:"stemGlass", gray:0xbbbbbb, metricHeight});
  person.fit(camera, {x, top, bottom, depth, lowerLandmark}, yaw, pitch);
Use top=head_top_y and bottom=lower.y from person_placement, with lowerLandmark=lower.kind.
The default landmark is "feet". Use "waist" when bottom is a waist coordinate.
Use kind "stemGlass", "tumbler" or "phone" and metricHeight in world units.
Use optional colors:{skin,top,bottom,hair} for the actor and color for the prop, all as packed RGB hex values.
The hair value makes a fitted cap that follows the head. For a longer silhouette, attach the fitted
pieces on the actual head using person.attachToHead(mesh) in local unit-sphere coordinates.
The default gray takes equal-RGB values such as 0xaaaaaa.
Choose side as the anatomical arm near the action, and elbowWorld as the observed elbow
projected with worldAt. Author the contacts directly with either of these calls:
  person.poseArm(side, elbowWorld, gripWorld);
  person.hold(side, glass, {at:"backRim", target:rimWorld, viaElbow:elbowWorld, rotation});
The first fits the existing shoulder, chosen elbow and hand. The second places the rim,
derives the grip from that same prop and fits the arm through the chosen elbow.
For ordinary lowered cups, use at:"grip" and a target chest-height wrist point. For a sip
use rimWorld = person.anchor("mouth") and the rim edge nearest the face. For a clink,
give the two applicable rim edges the same rimWorld in the same frame. Use one shared
gripWorld for both hands in a clasp, or the partner's actual waist for a waist contact.
Size props from observed height in world units at their depth. Each prop has its own
planned ID and stays fixed to the hand throughout the pose update.
For distinctive silhouettes, build independent local actors and use placeChain on
[shoulderLocal, elbowLocal, handLocal] with relativeTo:actor. Use the same grip and rim
point rule with those meshes. Set the duration and release of every contact from the target frames.
"""


SURFACE_GEOMETRY = """For continuous shapes, import createRibbon from ../vendor/surface_geometry.js.
createRibbon({sectionCount, pointsPerSection, material}) returns {mesh, update}. Add mesh to
its scene group and tag it. Then update(sections), an array of ordered cross-sections of
world-space Vector3 points. Use 2 points across a thin stroke, wing or wake, or 3 to 4
for a curved crest. Keep neighboring rows connected and the stroke or crest silhouette
legible through the motion. Use a double-sided material only if both sides are visible.
"""


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def zoom_cue(reference, authoring=False):
    if not reference:
        return ""
    frames = reference["frame_ids"]
    scales = [round(value, 4) for value in reference["target_scale_track"]]
    cue = (
        f"Measured target scale relative to frame 0 at frames {frames}: {scales}. "
        "Use this target track to constrain the global zoom across retained landmarks.\n"
    )
    if authoring:
        cue += ("Set camera.zoom from these frame keys while preserving its base field of view. "
                "Keep the retained geometry fixed during this measured global zoom.\n")
    return cue


def planning(instruction, count, required, zoom=None):
    quality_checks = []
    if "gaze" in required:
        quality_checks.append("Use a gaze check with target.state. Compare visible face or chin direction and what "
                              "the subject is looking toward at two or more frames. Prefer opening and later phases.")
    elif quality.removes_gaze(instruction):
        quality_checks.append("The gaze in the instruction describes the source action being removed. "
                              "Use contact or event checks for the visible replacement and its later changes. "
                              "Use the visible head pose for context when relevant. Leave out standalone gaze checks.")
    if "continuity" in required:
        quality_checks.append("Use a continuity check that includes the last target frame and an earlier frame in "
                              "the second half. Use target.state to describe the actual pose and movement at those times, "
                              "and target.changes as a boolean for visible pose or position changes of retained subjects. "
                              "For an early interaction, observe the actors after separation and record their continuing motion.")
    if "contact" in required:
        quality_checks.append("For gestures or contact that may repeat, inspect the later target samples for renewed "
                              "contact, pose changes and the final release. Record each visible return in a linked check.")
    quality_cue = "\n".join(quality_checks)
    focus_check = ""
    if FOCUS_EDIT.search(instruction):
        focus_check = (
            "Check which visible subject edges stay sharp and which are optically softened. "
            "Include the state where the requested focal plane is established.\n"
        )
    motion_check = ""
    if MOTION_BLUR_EDIT.search(instruction):
        motion_check = (
            "Motion blur comes from exposure of the moving object. Keep its visible shapes and "
            "evaluate the local blur and speed in its checks. Give the blur no separate object ID.\n"
        )
    return f"""Plan a sparse procedural white model of the edited result shown in the color target.
Original edit instruction: {instruction}
The target clock is 24 fps, valid frame IDs 0 through {count - 1}. The source image is context.
The instruction describes the edit from source to target. Set the opening state from the
real first target frame, including changes already present. Add a transition within the
candidate only when it is visible between target observations. Follow the actual target
timeline when an inferred transition from the wording would have a different timing.
{zoom_cue(zoom)}If you need more evidence, respond with only {{"need_frames":[frame IDs]}} to obtain marked target frames.
An overview frame can be requested once at larger size with coordinate rulers.
The output is one scene viewed through one camera at each instant. Contact sheets contain different
target times for analysis. Model those moments on a shared timeline.
The output uses simple colored materials. In each retained object's detail, briefly record the target
colors needed to identify its visible parts. If the edit changes color or colored lighting, put the
observed color and timing in the relevant existing event check. Keep omitted scenery out of the plan.
Read the target overview from left to right and then from top to bottom if it has two rows.
Its action tiles may crop the existing letterbox, so use the marked frames for positions.
Use at least one
informative interior frame to check changing motion, timing, or a transition. Request
more frames when the exact contact, speed, release or direction cannot be seen yet.
Every event time must match an observed target frame (frame ID / 24). Describe the seen state at that
time and use a different event for another seen state.
For contact, inspect approach, contact and aftermath. If contact starts before the clip,
use held contact and release. Choose observations from the actual color target.

Otherwise return one JSON plan with these arrays:
objects: role is "subject" or "anchor"; form is "solid", "articulated" or "assembly". A solid is exactly one
plain shaded mesh without texture, per-vertex colors, material arrays or wireframe.
Every anchor is solid. Treat a moving multipart subject or procedural effect as articulated
or assembly when one plain mesh cannot express the edit.
Give each independently held prop its own solid object and ID. Two people with separate
vessels need two prop IDs even while their rims touch.
{OBJECT_FIELDS}
{SCOPE_FIELDS}
events: {{id, time, observation, objects, acceptance_check}}. time is a number in seconds on the target clock;
objects is the list of participating IDs. Each admitted object needs at least one event.
omitted: a JSON array of short strings, e.g. ["bystander", "background texture"].
alignment_checks: {{id, event, kind, frames, target}}. event is an existing event ID.
{TARGET_FIELDS}
{ACCEPTANCE_EVENTS}
{PERSON_PLACEMENT}
{REVIEW_DETAIL}
{focus_check}{motion_check}{quality_cue}
Required kinds: {', '.join(required) if required else 'whichever checks express this edit'}.
Record observed screen position, scale/crop, timing and contact as applicable.
Read x from the lower ruler and y from the left ruler in the marked target images.
The rulers span the full encoded frame including black bars, with y=0 at the top and y=1
at the bottom. Scale and placement refer to the image inside the rulers.
For a retained subject, quantify visible center/height and left-right order at decisive
frames. For a zoom, estimate the final-to-initial landmark size ratio from target frames.
For a held contact, describe where it begins and where the hand/object is released.
Preserve the subsequent visible motion of the retained people, including resumed or changed gestures.
Admit each object only if removing it would lose visible evidence of the requested edit.
Include the simplest landmark if the edit depends on a visible boundary. Omit irrelevant
people, scenery and surface detail. Unedited people are not scale or composition landmarks.
Use an edited or physically interacting subject, or a single simple landmark, to convey
scale. Record which hands, props or body parts make each required contact. Keep short
observations. Respond with the JSON only."""


def build(plan, settings, zoom=None, focus_edit=False, actor_tracks=False, motion_blur=False):
    shapes = []
    people = [obj for obj in plan["objects"] if obj["person"]]
    if len(people) > 1:
        shapes.append(PARTNER_GEOMETRY)
    elif people and people[0]["form"] == "articulated":
        shapes.append(POSE_GEOMETRY)
    if any(not obj["person"] and obj["form"] in {"assembly", "articulated"}
           for obj in plan["objects"]):
        shapes.append(SURFACE_GEOMETRY)
    if focus_edit:
        shapes.append(FOCUS_GEOMETRY)
    if motion_blur:
        shapes.append(MOTION_BLUR_GEOMETRY)
    geometry = "".join(shapes)
    result_format = "Return only the complete JS module. The controller writes and renders it."
    if actor_tracks:
        last = settings["target_original_frame_count"] - 1
        result_format = (ACTOR_TIMELINE + f"Use frame IDs 0 through {last}. The controller handles tail padding.\n"
                         "Reply with one actor_timeline JSON object or one complete JS code fence.")
    return f"""Author the scene for the frozen edit plan.
Frozen plan: {compact(plan)}
Settings: {compact(settings)}
{zoom_cue(zoom, authoring=True)}The scene runtime creates the canvas, black letterbox, seek and render. Import
THREE from ../vendor/three.module.js as a namespace. The shared ../vendor/stage_runtime.js
exports install, worldAt, placeSegment, sampleTrack, fitScreenHeight and placeChain. Use these helpers
to express visible geometry and action in a small, readable module.
For JavaScript create a scene and PerspectiveCamera, then call install({{scene, camera, update}})
during module evaluation so the renderer can seek immediately.
When matching an observed position, worldAt(camera, x, y, depth) gives a world point at
positive view-axis depth from encoded full-frame fractions x and y (top-left origin).
Depth is the positive distance forward from the camera. With a camera at z=8 viewing a
subject at z=0 directly in front of it, use depth=8.
For a person or animal, use its observed head and lowest visible point at the same depth
to set the visible size, using the positive distance between those projected points.
Screen y increases downward. Place the camera before projecting and preserve screen left/right.
fitScreenHeight(actor, camera, {{x, top, bottom, depth, localTop, localBottom}}) pins the
actor's local center line at the projected bottom and matches the visible top. Use connected
local geometry for body, head and neck before fitting the whole actor.
Use placeSegment(mesh, start, end) to orient and scale a unit-height cylinder or box
along a limb, prop, or support (endpoints are world-space THREE.Vector3 values).
Set the segment's cross-section first. This helper changes local Y length and leaves X/Z thickness.
placeChain({{segments, markers, overlap, relativeTo}}, points) fits caller-owned unit-height
limb meshes and optional markers. Pass relativeTo only for points local to that object.
Each markers entry is placed at its corresponding point index. Use null for unmarked joints.
The optional overlap is in world units. Use a small overlap at internal joints.
For two parts touching, reuse one actual 3D endpoint for both parts.
{geometry}sampleTrack(frame, [[frameId, numberOrNumericArray], ...]) linearly samples and holds endpoints.
Use short ordered pose tracks to preserve observed motion and timing.
update(t, frame) sets every moving part at time t. Keep the JS concise, around 3000
output tokens or fewer when possible. Build only the necessary visible geometry.
update is deterministic and can be called in any order at 24 fps. Keep the main module concise.
Use the already supplied color target to match positions and silhouettes at the observed frames.
When a target person detail sheet is attached, use it to fit the face direction, clothing silhouette
and limb placement at the labelled times.
Use the opening, transitions and ending as observed within the target. An edited state
already visible in the first target frame must be present from the start.
Coordinates in the plan use the full encoded frame. The scene viewport is its active rectangle.
Tag every drawable or its nearest group with userData.editObject equal to its frozen object ID.
Each solid uses one plain Mesh, without texture, vertex colors, material arrays or wireframe.
Use simple opaque matte colors close to the target for retained subjects and props. Keep materials
stable across the clip unless the target shows a color change. Color the surfaces that form the body, sleeves and legs. Build a separate piece of clothing only
when its silhouette matters, and fit it around the torso on the same local rig. Use continuous neck,
shoulder, elbow and wrist joints with enough overlap to stay attached during movement. Keep hair on
the head and clothing on the body through rotation and motion. When using a neutral background,
choose a matte gray that separates the silhouette of the retained clothing and hands at video scale.
Keep the materials neutral if the real target is a black-and-white shot.
Use colored illumination or emission for an observed edited light. Keep edit-relevant shadows and depth separation.
For planar geometry, make its visible side face the camera.
Use only procedural shapes; no masks, external assets or reference pixels.
Reproduce the whole retained motion after an edited interaction. Add keys for the later poses and
the last observed frame so release does not freeze a moving subject. A held prop follows its hand.
Where gaze matters, orient a visible face silhouette with nose or chin toward the target point.
Pitch the head locally while preserving neck attachment. Keep the head pose at later verified times. For contact, derive the actual end of the hand or prop track from
the same contact point as the other actor or surface; keep the contact visible in projection.
{result_format}"""


def review(instruction, plan, encoded, zoom=None, luma=None):
    subject = "actual encoded video" if encoded else "rendered preview"
    checks = [{key: check[key] for key in ("id", "kind", "frames")}
              for check in plan["alignment_checks"]]
    objects = [{key: obj[key] for key in ("id", "name", "relationship")}
               for obj in plan["objects"]]
    critical = [{key: event[key] for key in ("time", "acceptance_check")}
                for event in plan["events"] if event.get("acceptance_check")]
    placement_cue = ""
    if plan.get("person_placement"):
        placement_cue = (
            f"Planned person placements: {compact(plan['person_placement'])}. "
            "Verify those target landmarks against the images. Check head-to-waist for a cropped torso "
            "and head-to-feet for a full standing figure.\n"
        )
    luma_cue = ""
    if luma:
        luma_cue = (
            "A measured brightness warning identifies a stable target region that changes in the "
            f"candidate: {compact(luma)}. Inspect it against the edit and the visual evidence.\n"
        )
    focus_cue = ""
    if FOCUS_EDIT.search(instruction):
        focus_cue = (
            "Check edge sharpness across the specified focal plane. A simplified, "
            "low-detail silhouette with a hard outline still has a sharp edge.\n"
        )
    motion_cue = ""
    if MOTION_BLUR_EDIT.search(instruction):
        motion_cue = (
            "Check acceleration at the paired timestamps and whether the blur remains local "
            "to the moving geometry. Inspect the edges of the stationary structure as well.\n"
        )
    gaze_cue = ("For gaze, inspect the actual face or chin and state its direction relative to the prop, machine or partner.\n"
                "A plain sphere with no readable direction fails a required gaze check.")
    if quality.removes_gaze(instruction):
        gaze_cue = ("Judge the requested replacement action and visible changes in its pose and contact. "
                    "A hidden eye direction is compatible with intended face coverage. A gaze direction from the "
                    "removed action does not decide these checks.")
    return f"""Independently inspect the {subject} against the color target.
In the attached overview, each TARGET panel is directly above the WHITE MODEL panel at the
same frame. Use the overview for full-frame composition and the sequence of action.
When DETAIL sheets are attached, they show the same native-pixel crop in both videos at the
labelled frame. Use them for visible local details such as contact, gaze, expression and small objects.
Pass a check only when the visible evidence supports it. For an unreadable detail that the check
depends on, mark the check failed and state which detail could not be verified.
Original edit instruction: {instruction}
Checks and their target frame IDs: {compact(checks)}
Timestamps to inspect closely for the linked checks: {compact(critical)}
Objects declared by the author: {compact(objects)}
{zoom_cue(zoom)}{luma_cue}{focus_cue}{motion_cue}{placement_cue}Judge required geometry, screen position/crop, action, contact and timing from the images.
For each check, first state the visible target state at a supplied frame number, then state
what the white model shows at that same frame. A check name guides where to look.
Verify the actual opening state and changes within the supplied target frames. The edit
instruction describes the change from the source video to the target result.
For each linked timestamp, use the target pixels to identify the actual phase before
comparing. A missing edit-defining action or state visible in the target fails that check.
Use what the images show to determine motion, position and contact.
Check that the matte colors identify the same retained subjects and props as the target. For a visible
color or lighting edit, check its hue family and timing in the corresponding planned check. Allow simple
colors and naturally neutral parts. Flag material errors that hide or change the edited content.
Verify neutral materials when the real target is black and white.
Check that each retained object is needed and that foreground, contact and motion remain readable.
Count the participants needed for the edit from the TARGET panels and verify the count
directly in the WHITE MODEL panels. Omit unedited people shown only as scale or context.
Allow simplified shape and empty areas if the edit is clear. Flag concrete consequential deviations.
For boundary edits, compare both sides against the target. If the instruction explicitly
preserves a visible element needed to recognize the edit, check that its rendered counterpart is present.
For visible contact, verify that the participating surfaces meet and that the rest of the pose unfolds
at the observed later frames. If the target actors keep moving after a release, a frozen candidate fails continuity.
{gaze_cue}
Independently check scene_integrity across shown frames. Verify one scene view per video frame. For each retained
person inspect neck-to-torso, shoulders and wrists, and confirm clothing conforms to and moves with the body.
Scan above and around the head and silhouette for detached hair or extra body parts at every paired time.
An obvious detached body part, floating hair, clothing panel, or multiple scene views fails integrity.
Use the detail crops where present. For a non-human scene check only its single-view layout.
Recheck the adjacent matched panels before alleging a large scale or crop error.
Return only JSON: {{"checks":[{{"id":"planned check id","passed":true,"observation":"short visual evidence"}}],
"scope_issue":null,"scene_integrity":{{"passed":true,"observation":"concrete visible evidence"}}}}.
Include each planned check exactly once. A failed scene_integrity needs the shown frames and a specific fix.
Example failed item: {{"id":"planned check id","passed":false,"observation":"the rim is below the mouth",
"frames":[12],"fix":"lift the rim to the mouth at frame 12"}}. Replace the example frame and ID.
List only the failed frame IDs belonging to that check in frames. The observation can also
mention other attached frames to explain the difference.
If unnecessary geometry appears, set scope_issue to a brief actionable description."""


def repair(notes, protected, source, focused=False, actor_tracks=False):
    if actor_tracks:
        previous, _ = json.JSONDecoder().raw_decode(source.split("const spec = ", 1)[1])
        alternative = "" if focused else " Use a complete JS module if the compiled format cannot express the fix."
        return f"""Correct the reported issues in the compiled timeline.
In an attached evidence grid, TARGET is directly above WHITE MODEL for the same frame.
Use any DETAIL pair to locate local fixes and the overview to preserve full-frame placement and timing.
Findings: {compact(notes)}
Preserve approved checks, frames and colors: {compact(protected)}
Keep the approved actor, prop and anchor IDs. Keep actor angles in radians.
Repair detached parts within one actor and keep later poses and visual gaze directions.
Return the complete {{"actor_timeline":{{...}}}} JSON with only the necessary track changes.{alternative}
Current actor_timeline: {compact(previous)}"""
    alternative = ("Use exact edits restricted to the reported issue."
                   if focused else "For a large structural fix, return one complete JS code fence instead.")
    return f"""Correct only the listed issues in the saved module.
In an attached evidence grid, TARGET is directly above WHITE MODEL for the same frame.
Use any DETAIL pair to locate local fixes and the overview to preserve full-frame placement and timing.
Findings: {compact(notes)}
When the renderer reports several recent findings, preserve useful fixes while resolving the current
error. For an out-of-reach contact, first align the participants, prop and active limb to the target.
Preserve the already approved checks, frames and colors: {compact(protected)}
The controller applies exact edits sequentially. Reply only with JSON
{{"edits":[{{"before":"a unique exact substring","after":"replacement"}}]}}.
Use short, specific replacements. {alternative}
Current module:
{source}"""
