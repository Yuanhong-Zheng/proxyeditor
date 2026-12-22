"""Compile a validated stock actor and hand-held prop timeline into a scene."""

import json
from math import isfinite, pi
import re


COMPILED_HEADER = "// Scene compiled from actor_timeline.\n"
VESSELS = {"stemGlass", "tumbler"}
PERSON_COLOR_PARTS = {"skin", "top", "bottom", "hair"}


def _finite(value):
    try:
        return type(value) in (int, float) and isfinite(value)
    except OverflowError:
        return False


def _vector(value, size, label):
    if not isinstance(value, list) or len(value) != size or not all(map(_finite, value)):
        raise ValueError(f"{label} must have {size} finite numbers")
    return value


def _span(value, label):
    _, top, bottom, depth = _vector(value, 4, label)
    if top >= bottom or depth <= 0:
        raise ValueError(f"{label} needs top < bottom and positive depth")


def _point(value, label):
    if _vector(value, 3, label)[2] <= 0:
        raise ValueError(f"{label} needs positive depth")


def _gray(value, label):
    if type(value) is not int or not 0 <= value <= 255:
        raise ValueError(f"{label} must be a single grayscale integer from 0 to 255")


def _color(value, label):
    if not isinstance(value, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        raise ValueError(f"{label} must be an sRGB string in #RRGGBB form")


def _index(rows, name):
    if not isinstance(rows, list):
        raise ValueError(f"actor_timeline.{name} must be an array")
    result = {}
    for row in rows:
        key = row.get("id") if isinstance(row, dict) else None
        if not isinstance(key, str) or not key or key in result:
            raise ValueError(f"Give each {name} entry a distinct id")
        result[key] = row
    return result


def _key_frames(frames, count, label):
    if (not frames or any(type(frame) is not int or not 0 <= frame < count for frame in frames)
            or frames != sorted(set(frames))):
        raise ValueError(f"{label} needs unique ascending frame IDs before target padding")


def eligible(plan):
    objects = plan["objects"]
    actors = [row for row in objects if row["person"]]
    props = [row for row in objects if not row["person"] and row["role"] == "subject"]
    anchors = [row for row in objects if row["role"] == "anchor"]
    return (1 <= len(actors) <= 2 and 1 <= len(props) <= 2
            and len(anchors) <= 2
            and all(row["form"] == "articulated" for row in actors)
            and all(row["form"] == "solid" for row in props + anchors))


def _validate_actors(actors, count):
    for key, actor in actors.items():
        _gray(actor.get("gray", 176), f"{key}.gray")
        colors = actor.get("colors", {})
        if not isinstance(colors, dict) or colors.keys() - PERSON_COLOR_PARTS:
            raise ValueError(f"{key}.colors may contain skin, top, bottom and hair")
        for part, color in colors.items():
            _color(color, f"{key}.colors.{part}")
        if actor.get("lowerLandmark", "feet") not in ("feet", "waist"):
            raise ValueError(f"{key}.lowerLandmark must be feet or waist")
        keys = actor.get("keys")
        if not isinstance(keys, list) or any(not isinstance(row, list) or len(row) != 2 for row in keys):
            raise ValueError(f"{key}.keys must contain [frame,[x,top,bottom,depth,yaw,pitch]]")
        _key_frames([row[0] for row in keys], count, key)
        for frame, transform in keys:
            placement = _vector(transform, 6, key)
            _span(placement[:4], key)
            yaw, pitch = placement[4:]
            if abs(yaw) > pi or abs(pitch) > pi / 2:
                raise ValueError(f"{key} frame {frame}: use radians with yaw in [-π,π] and pitch in [-π/2,π/2]; "
                                 f"received yaw={yaw}, pitch={pitch}")
        if "gait" in actor:
            gait = actor["gait"]
            fields = ("cycles", "stride", "lift")
            if not isinstance(gait, dict) or any(not _finite(gait.get(field)) or gait[field] < 0 for field in fields):
                raise ValueError(f"{key}.gait needs nonnegative cycles, stride and lift")
            if gait["lift"] > 0.10:
                raise ValueError(f"{key}.gait.lift must be at most 0.10")


def _validate_props(props, actors, clinks, count):
    slots = set()
    registered = {key: {} for key in clinks}
    for key, prop in props.items():
        kind = prop.get("kind")
        if kind not in ("phone", "stemGlass", "tumbler"):
            raise ValueError(f"{key}.kind must be phone, stemGlass or tumbler")
        actor, side = prop.get("actor"), prop.get("side")
        if not isinstance(actor, str) or actor not in actors or side not in ("left", "right"):
            raise ValueError(f"{key} needs an actor ID and anatomical left or right side")
        if (actor, side) in slots:
            raise ValueError(f"Assign only one prop to {actor}'s {side} hand")
        slots.add((actor, side))
        _gray(prop.get("gray", 208), f"{key}.gray")
        if "color" in prop:
            _color(prop["color"], f"{key}.color")
        _span(prop.get("size"), f"{key}.size")
        keys = prop.get("keys")
        if not isinstance(keys, list) or any(not isinstance(row, dict) for row in keys):
            raise ValueError(f"{key}.keys must contain pose objects")
        _key_frames([row.get("frame") for row in keys], count, key)
        for row in keys:
            mode = row.get("mode")
            if mode not in (("grip", "mouth", "clink") if kind != "phone" else ("grip",)):
                raise ValueError(f"Invalid {key} pose mode for {kind}: {mode}")
            _point(row.get("elbow"), f"{key} elbow")
            if mode == "grip":
                _point(row.get("point"), f"{key} grip")
            if "rotation" in row:
                if mode == "clink":
                    raise ValueError(f"{key} clink uses a shared orientation; omit its rotation")
                _vector(row["rotation"], 3, f"{key} rotation")
            if mode == "clink":
                clink = row.get("clink")
                if not isinstance(clink, str) or clink not in clinks:
                    raise ValueError(f"{key} clink key needs an existing clink ID")
                registered[clink].setdefault(key, []).append(row["frame"])

    for key, clink in clinks.items():
        left, right = clink.get("left"), clink.get("right")
        if (not isinstance(left, str) or not isinstance(right, str) or left == right
                or left not in props or right not in props
                or props[left]["kind"] not in VESSELS or props[right]["kind"] not in VESSELS
                or props[left]["actor"] == props[right]["actor"]):
            raise ValueError(f"{key} needs two distinct actors' vessels as left and right")
        _point(clink.get("point"), f"{key} contact")
        linked = registered[key]
        if set(linked) != {left, right} or linked[left] != linked[right]:
            raise ValueError(f"Both {key} vessels need clink keys at the same frame IDs")


def compile_module(spec, plan, count):
    if not eligible(plan) or not isinstance(spec, dict):
        raise ValueError("actor_timeline is for approved upright actors with hand-held props")
    actors = _index(spec.get("actors"), "actors")
    props = _index(spec.get("props"), "props")
    clinks = _index(spec.get("clinks", []), "clinks")
    anchors = _index(spec.get("anchors", []), "anchors")
    if (set(actors) != {obj["id"] for obj in plan["objects"] if obj["person"]}
            or set(anchors) != {obj["id"] for obj in plan["objects"] if obj["role"] == "anchor"}
            or set(props) != {obj["id"] for obj in plan["objects"] if not obj["person"] and obj["role"] == "subject"}):
        raise ValueError("Timeline actor, prop and anchor IDs must equal the corresponding approved object IDs")
    _validate_actors(actors, count)
    _validate_props(props, actors, clinks, count)
    for key, anchor in anchors.items():
        left, top, right, bottom, depth, thickness = _vector(anchor.get("box"), 6, f"{key}.box")
        if left >= right or top >= bottom or depth <= 0 or thickness <= 0:
            raise ValueError(f"{key}.box needs ordered corners, positive depth and positive thickness")
        _gray(anchor.get("gray", 112), f"{key}.gray")
        if "color" in anchor:
            _color(anchor["color"], f"{key}.color")
    _gray(spec.get("background", 96), "background")
    fov = spec.get("fov", 45)
    if not _finite(fov) or not 0 < fov < 180:
        raise ValueError("fov must be between 0 and 180 degrees")
    payload = json.dumps(spec, ensure_ascii=True, allow_nan=False, sort_keys=True, indent=2)
    return COMPILED_HEADER + f"""import * as THREE from '../vendor/three.module.js';
import {{install, worldAt}} from '../vendor/stage_runtime.js';
import {{createActorTimeline}} from '../vendor/actor_timeline.js';

const spec = {payload};
const scene = new THREE.Scene();
scene.background = new THREE.Color((spec.background ?? 96) * 0x010101);
const camera = new THREE.PerspectiveCamera(spec.fov ?? 45, 1, 0.03, 200);
scene.add(new THREE.HemisphereLight(0xffffff, 0x555555, 2.0));
const key = new THREE.DirectionalLight(0xffffff, 1.8);
key.position.set(-3, 5, 4);
scene.add(key);
for (const anchor of spec.anchors ?? []) {{
  const [left, top, right, bottom, depth, thickness] = anchor.box;
  const a = worldAt(camera, left, top, depth);
  const b = worldAt(camera, right, bottom, depth);
  const box = new THREE.Mesh(
    new THREE.BoxGeometry(b.x - a.x, a.y - b.y, thickness),
    new THREE.MeshStandardMaterial({{color: anchor.color ?? (anchor.gray ?? 112) * 0x010101}}),
  );
  box.position.copy(a).lerp(b, 0.5);
  box.userData.editObject = anchor.id;
  scene.add(box);
}}
const pose = createActorTimeline(scene, camera, spec, {str(any(check["kind"] == "gaze" for check in plan["alignment_checks"])).lower()});
install({{scene, camera, update: (_seconds, frame) => pose(frame)}});
"""
