"""Object plan and renderer evidence for the V2.2 edit condition."""
import hashlib
import json
import math
import re


VERSION = "2.2"
OPTIMIZED_VERSION = "2.3"
ALIGNED_VERSION = "2.4"
GROUPED_FRAME_VERSIONS = (OPTIMIZED_VERSION, ALIGNED_VERSION)
SCOPE_VERSIONS = (VERSION, *GROUPED_FRAME_VERSIONS)


def read_repair_records(scene, read_json):
    """Read a historical separate repair log when the result stores only its count."""
    found = []
    for name in ("refinements.json", "repair_log.json"):
        path = scene / name
        if path.is_file() and not path.is_symlink():
            found.append(read_json(path))
    if len(found) > 1 and found[0] != found[1]:
        raise ValueError("Separate V2.2 repair logs disagree")
    return found[0] if found else None


def normalize_result(result, repair_records=None):
    """Read equivalent V2.2 metadata spellings without changing the generated evidence."""
    normalized = dict(result)
    repairs = normalized.get("refinement_passes")
    inline_records = normalized.get("repairs")
    if repair_records is None:
        repair_records = inline_records
    elif inline_records is not None and inline_records != repair_records:
        return normalized
    if type(repairs) is int:
        if repairs == 0 and repair_records in (None, []):
            normalized["refinement_passes"] = []
        elif isinstance(repair_records, list) and len(repair_records) == repairs:
            normalized["refinement_passes"] = repair_records
    review = normalized.get("scope_review")
    if isinstance(review, dict) and review:
        meaningful = any(isinstance(value, str) and value.strip()
                         or isinstance(value, list) and any(isinstance(item, str) and item.strip() for item in value)
                         for value in review.values())
        if meaningful:
            normalized["scope_review"] = json.dumps(review, ensure_ascii=False)
    return normalized


def _indexed(rows, kind):
    if not isinstance(rows, list) or not rows:
        raise ValueError(f"edit_plan.json needs a nonempty {kind} list")
    result = {}
    for row in rows:
        key = row.get("id") if isinstance(row, dict) else None
        if not isinstance(key, str) or not re.fullmatch(r"[a-z][a-z0-9_]*", key) or key in result:
            raise ValueError(f"Each {kind} entry needs a unique lowercase id: {key}")
        result[key] = row
    return result


def validate_plan(plan, duration, *, allow_empty_objects=False):
    neutral_audio = plan.get("audio_only_no_visible_condition") is True
    if neutral_audio and (not allow_empty_objects or plan.get("objects") != []):
        raise ValueError("An empty visual condition is only supported for sound-only edits without retained objects")
    objects = {} if neutral_audio else _indexed(plan.get("objects"), "objects")
    events = _indexed(plan.get("events"), "events")
    omitted = plan.get("omitted")
    if not isinstance(omitted, list) or any(not isinstance(item, str) or not item.strip() for item in omitted):
        raise ValueError("omitted must list the visible context deliberately left out")
    for key, item in objects.items():
        if any(not isinstance(item.get(field), str) or not item[field].strip()
               for field in ("name", "necessity", "detail")):
            raise ValueError(f"{key} needs a name, its necessity for the edit, and a detail limit")
        if item.get("role") not in ("subject", "anchor"):
            raise ValueError(f"{key} needs role subject or anchor")
        if item.get("form") not in ("solid", "articulated", "assembly"):
            raise ValueError(f"{key} needs form solid, articulated, or assembly")
        if item["role"] == "anchor" and item["form"] != "solid":
            raise ValueError(f"Use one plain solid for anchor {key}")
    used = set()
    for key, event in events.items():
        time = event.get("time")
        if (type(time) not in (float, int) or not math.isfinite(time) or not 0 <= time <= duration + 0.001
                or not isinstance(event.get("observation"), str) or not event["observation"].strip()):
            raise ValueError(f"{key} needs a target time and an observable edit state")
        ids = event.get("objects")
        if (not isinstance(ids, list) or (not ids and not neutral_audio)
                or any(not isinstance(i, str) or i not in objects for i in ids)):
            raise ValueError(f"{key} must refer to admitted object ids")
        used.update(ids)
    if used != objects.keys():
        raise ValueError(f"Objects without an edit event: {sorted(objects.keys() - used)}")
    return objects


# Inspect the scene passed to Three.js by the actual WebGL draw, including animated children.
INSTALL_OBSERVER = r"""
async ({forms, depthOfField}) => {
  const {Scene} = await import('/vendor/three.module.js');
  const classifyPass = depthOfField
    ? (await import('/vendor/depth_of_field.js')).classifyDepthOfFieldPass
    : null;
  const original = Scene.prototype.onBeforeRender;
  const peaks = Object.fromEntries(Object.keys(forms).map(id => [id, 0]));
  const maxLabels = 3;
  const problems = {
    outside: {prefix: 'Visible geometry outside the object plan: ', labels: new Set()},
    material: {prefix: 'Use one plain shaded mesh for solid ', labels: new Set()},
    multiple: {prefix: 'Extra geometry in plain solid ', labels: new Set()},
  };
  let draws = 0;

  function note(problem, label) {
    const {labels} = problems[problem];
    // Retain one extra label to signal that the displayed list was shortened.
    if (labels.size <= maxLabels) labels.add(label);
  }

  function scopeError() {
    const messages = [];
    for (const {prefix, labels} of Object.values(problems)) {
      if (!labels.size) continue;
      const names = [...labels].slice(0, maxLabels).map(label => {
        const name = String(label).replace(/[\s\u0000-\u001f\u007f]+/g, ' ').trim();
        return name.length <= 48 ? name : name.slice(0, 45) + '...';
      });
      messages.push(prefix + names.join(', ') + (labels.size > maxLabels ? ', ...' : ''));
    }
    return messages.join(' | ') || null;
  }

  Scene.prototype.onBeforeRender = function(renderer, ...args) {
    original.call(this, renderer, ...args);
    if (renderer.domElement !== document.querySelector('canvas')) return;
    const target = renderer.getRenderTarget();
    const pass = classifyPass?.(this, renderer, target);
    if (pass === 'composite' || (target && pass !== 'sample')) return;
    draws++;
    const counts = new Map();
    this.traverseVisible(node => {
      if (!(node.isMesh || node.isLine || node.isPoints || node.isSprite)) return;
      if (node.isInstancedMesh && node.count === 0) return;
      let owner = node;
      while (owner && !owner.userData?.editObject) owner = owner.parent;
      const id = owner?.userData.editObject;
      if (typeof id !== 'string' || !Object.hasOwn(forms, id)) {
        note('outside', node.name || node.type);
        return;
      }
      const instances = node.isInstancedMesh ? node.count : 1;
      counts.set(id, (counts.get(id) || 0) + instances);
      if (forms[id] === 'solid' && (!node.isMesh || Array.isArray(node.material)
          || node.material?.map || node.material?.vertexColors || node.material?.wireframe)) {
        note('material', id);
      }
    });
    for (const [id, count] of counts) {
      peaks[id] = Math.max(peaks[id], count);
      if (forms[id] === 'solid' && count > 1) note('multiple', id);
    }
  };
  window.__readEditScope = () => ({draws, error: scopeError(), max_visible_drawables: peaks});
}
"""


def observe(page, objects, *, depth_of_field=False):
    page.evaluate(INSTALL_OBSERVER, {
        "forms": {key: obj["form"] for key, obj in objects.items()},
        "depthOfField": depth_of_field,
    })


def inspect(page, *, final):
    result = page.evaluate("window.__readEditScope()")
    if result["error"]:
        raise ValueError(result["error"])
    if not result["draws"]:
        raise ValueError("No audited Three.js draw; seek(t) must render the scene to the canvas")
    missing = [key for key, count in result["max_visible_drawables"].items() if not count]
    if final and missing:
        raise ValueError(f"Admitted objects missing throughout the video: {missing}")
    return result["max_visible_drawables"]


def save_report(scene, plan_bytes, counts, frames):
    report = dict(plan_sha256=hashlib.sha256(plan_bytes).hexdigest(),
                  frames=frames, max_visible_drawables=counts)
    path = scene / "scope-audit.json"
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(report, indent=2) + "\n")
    temporary.replace(path)
