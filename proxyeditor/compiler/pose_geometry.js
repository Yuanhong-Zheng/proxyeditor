import * as THREE from './three.module.js';
import { fitScreenHeight, placeChain } from './stage_runtime.js';

function point(x = 0, y = 0, z = 0) {
  return new THREE.Vector3(x, y, z);
}

const BODY = new THREE.SphereGeometry(1, 16, 12);
const HAIR_CAP = new THREE.SphereGeometry(1.025, 16, 10, 0, 2 * Math.PI, 0, 1.30);
const LIMB = new THREE.CylinderGeometry(0.028, 0.029, 1, 12);
const SIDES = { left: 1, right: -1 };
const WAIST_Y = 0.49;
const NEAR_GAIT_LIMIT = 0.0025;
const NEAR_PASSIVE_LIMIT = 0.05;

function grayMaterial(gray) {
  if (!Number.isInteger(gray) || gray < 0 || gray > 0xffffff
      || (gray & 255) * 0x010101 !== gray) {
    throw new TypeError(`Use an equal-RGB hex value such as 0xaaaaaa for gray; received ${gray}`);
  }
  return new THREE.MeshStandardMaterial({ color: gray });
}

function flatMaterial(color) {
  if (!Number.isInteger(color) || color < 0 || color > 0xffffff) {
    throw new TypeError(`Use a packed RGB hex value for color; received ${color}`);
  }
  return new THREE.MeshStandardMaterial({ color });
}

// Find the bend with fixed segment lengths. Invalid poses remain visible as
// authoring errors instead of moving the requested contact to a different spot.
function bendJoint(label, start, end, hint, upper, lower) {
  const axis = end.clone().sub(start);
  const distance = axis.length();
  const minimum = Math.abs(upper - lower);
  const maximum = upper + lower;
  const roundoff = maximum * 1e-9;
  if (!Number.isFinite(distance) || distance === 0
      || distance < minimum - roundoff || distance > maximum + roundoff) {
    throw new RangeError(
      `${label}: limb endpoint is outside the reachable range. ` +
      `Distance ${distance.toFixed(4)}, allowed ${minimum.toFixed(4)}–${maximum.toFixed(4)} world units, ` +
      `ratio ${(distance / maximum).toFixed(3)} of maximum.`
    );
  }
  axis.divideScalar(distance);
  const bend = hint.clone().sub(start);
  bend.addScaledVector(axis, -bend.dot(axis));
  if (bend.lengthSq() < 1e-10) {
    const perpendicular = Math.abs(axis.y) < 0.8 ? point(0, 1) : point(1, 0);
    bend.copy(perpendicular.cross(axis));
  }
  const along = (upper ** 2 - lower ** 2 + distance ** 2) / (2 * distance);
  const offset = Math.sqrt(Math.max(0, upper ** 2 - along ** 2));
  return start.clone().addScaledVector(axis, along).addScaledVector(bend.normalize(), offset);
}

// One upright procedural actor. Local +Y is up and +Z is forward. Left and
// right are anatomical. Screen placement and contact inputs remain authored.
export function createUprightPerson(scene, {
  id, gray = 0xaaaaaa, colors = {}, armLengthScale = 1, legLengthScale = 1, faceDirection = false,
}) {
  for (const [name, value] of Object.entries({ armLengthScale, legLengthScale })) {
    if (!Number.isFinite(value) || value < 1 || value > 1.2) {
      throw new RangeError(`${id}: ${name} must be a fixed number from 1 to 1.2`);
    }
  }
  const neutral = grayMaterial(gray);
  const skin = colors.skin === undefined ? neutral : flatMaterial(colors.skin);
  const top = colors.top === undefined ? neutral : flatMaterial(colors.top);
  const bottom = colors.bottom === undefined ? neutral : flatMaterial(colors.bottom);
  const root = new THREE.Group();
  root.userData.editObject = id;
  scene.add(root);

  function mesh(geometry, position, scale, material) {
    const item = new THREE.Mesh(geometry, material);
    item.position.copy(position);
    item.scale.copy(scale);
    root.add(item);
    return item;
  }

  const head = mesh(BODY, point(0, 0.915), point(0.071, 0.085, 0.066), skin);
  if (colors.hair !== undefined) {
    const hair = new THREE.Mesh(HAIR_CAP, flatMaterial(colors.hair));
    hair.position.z = -0.025;
    head.add(hair);
  }
  if (faceDirection) {
    const crease = skin.clone();
    crease.color.multiplyScalar(0.40);
    for (const side of [-1, 1]) {
      const eye = new THREE.Mesh(BODY, crease);
      eye.position.set(0.34 * side, 0.13, 0.932);
      eye.scale.set(0.15, 0.072, 0.058);
      eye.rotation.y = 0.35 * side;
      head.add(eye);
    }
    const nose = new THREE.Mesh(BODY, skin);
    nose.position.set(0, -0.11, 0.97);
    nose.scale.set(0.21, 0.22, 0.37);
    head.add(nose);
  }
  mesh(BODY, point(0, 0.837), point(0.04, 0.067, 0.04), skin);
  mesh(BODY, point(0, 0.674), point(0.133, 0.168, 0.087), top);
  mesh(BODY, point(0, WAIST_Y), point(0.106, 0.117, 0.081), bottom);
  const arms = {};
  const legs = {};

  function createLimb(label, start, bend, rest, lengths, width, markerScale, tipScale, material, tipMaterial) {
    const scale = point(width, 1, width);
    return {
      label, start, bend, rest, lengths,
      segments: [mesh(LIMB, point(), scale, material), mesh(LIMB, point(), scale, material)],
      markers: [null, mesh(BODY, point(), markerScale, material), mesh(BODY, point(), tipScale, tipMaterial)],
    };
  }

  for (const [side, sign] of Object.entries(SIDES)) {
    arms[side] = createLimb(
      `${id}: anatomical ${side} arm`,
      point(sign * 0.109, 0.755), point(sign * 0.22, 0.55, 0.06),
      point(sign * 0.142, 0.443, 0.025), [0.164 * armLengthScale, 0.168 * armLengthScale], 1,
      point(0.031, 0.031, 0.031), point(0.031, 0.041, 0.024), top, skin,
    );
    legs[side] = createLimb(
      `${id}: anatomical ${side} leg`,
      point(sign * 0.057, 0.434), point(sign * 0.062, 0.23, 0.06),
      point(sign * 0.064, 0.026, 0.026), [0.211 * legLengthScale, 0.214 * legLengthScale], 1.35,
      point(0.039, 0.039, 0.039), point(0.039, 0.026, 0.068), bottom, bottom,
    );
  }

  function placeLimb(limb, start, joint, endpoint, scale) {
    placeChain({ segments: limb.segments, markers: limb.markers, overlap: 0.008 * scale },
      [start, joint, endpoint]);
    return limb.markers[2].getWorldPosition(point());
  }

  function move(limb, endpoint, bendHint, maxNear = 0) {
    if (!limb?.start?.isVector3 || !endpoint?.isVector3 || (bendHint && !bendHint.isVector3)) {
      throw new TypeError('Pose a named limb with world-space Vector3 points');
    }
    const start = root.localToWorld(limb.start.clone());
    const hint = bendHint || root.localToWorld(limb.bend.clone());
    const scale = root.getWorldScale(point()).y;
    const maximum = (limb.lengths[0] + limb.lengths[1]) * scale;
    const distance = start.distanceTo(endpoint);
    const ratio = distance / maximum;
    const clipped = maxNear > 0 && ratio > 1 && ratio <= 1 + maxNear;
    const actual = clipped ? start.clone().lerp(endpoint, maximum * (1 - 1e-9) / distance) : endpoint;
    const joint = bendJoint(limb.label, start, actual, hint, limb.lengths[0] * scale, limb.lengths[1] * scale);
    return { point: placeLimb(limb, start, joint, actual, scale), exact: !clipped,
      ratio, correction: actual.distanceTo(endpoint) };
  }

  // An authored arm uses the actor's shoulder and the supplied world joints.
  function poseArm(side, elbowWorld, gripWorld) {
    if (!Object.hasOwn(arms, side)) throw new TypeError('Pose an anatomical left or right arm');
    const limb = arms[side];
    const shoulder = root.localToWorld(limb.start.clone());
    const scale = root.getWorldScale(point()).y;
    return placeLimb(limb, shoulder, elbowWorld, gripWorld, scale);
  }

  // Set the pose basis from the crown and an observed lower landmark.
  // Bottom can be below the encoded frame for a cropped actor.
  function fit(camera, placement, yaw = 0, pitch = 0) {
    if (!Number.isFinite(yaw) || !Number.isFinite(pitch)) {
      throw new TypeError('Person yaw and pitch must be finite angles in radians');
    }
    const { lowerLandmark = 'feet', ...screenPlacement } = placement;
    if (lowerLandmark !== 'feet' && lowerLandmark !== 'waist') {
      throw new TypeError('Person lowerLandmark must be "feet" or "waist"');
    }
    const localBottom = lowerLandmark === 'waist' ? WAIST_Y : 0;
    root.rotation.y = yaw;
    fitScreenHeight(root, camera, { ...screenPlacement, localTop: 1, localBottom });
    setHeadAngles(0, pitch);
    for (const limb of [...Object.values(arms), ...Object.values(legs)]) {
      move(limb, root.localToWorld(limb.rest.clone()));
    }
  }

  function setHeadAngles(yaw, pitch) {
    if (![yaw, pitch].every(Number.isFinite)) {
      throw new TypeError("Head yaw and pitch must be finite radians");
    }
    head.rotation.set(pitch, yaw, 0, "YXZ");
  }

  function attachToHead(object) {
    if (!object?.isObject3D) throw new TypeError("Attach a local Three.js object to the head");
    head.add(object);
    return object;
  }

  function lookAtFace(worldTarget) {
    if (!worldTarget?.isVector3) throw new TypeError("Provide a world-space gaze point");
    const direction = root.worldToLocal(worldTarget.clone()).sub(head.position);
    if (direction.lengthSq() === 0 || !Number.isFinite(direction.lengthSq())) {
      throw new RangeError("The gaze point must differ from the head position");
    }
    setHeadAngles(
      Math.atan2(direction.x, direction.z),
      Math.atan2(-direction.y, Math.hypot(direction.x, direction.z)),
    );
  }

  function anchor(name) {
    if (name === 'mouth') return head.localToWorld(point(0, -0.33, Math.sqrt(1 - 0.33 ** 2)));
    if (name === 'waistBack') return root.localToWorld(point(0, WAIST_Y, -0.081));
    if (name === 'leftHand') return arms.left.markers[2].getWorldPosition(point());
    if (name === 'rightHand') return arms.right.markers[2].getWorldPosition(point());
    throw new TypeError(`Unknown human contact anchor: ${name}`);
  }

  // An optional local sample gait. Phase is in cycles and does not move the root.
  // Ankle excursions are bounded using fixed limb length, not frame-dependent scaling.
  function walk(phase, { stride = 0.18, lift = 0.045 } = {}) {
    if (![phase, stride, lift].every(Number.isFinite) || stride < 0 || lift < 0) {
      throw new TypeError('Walk needs finite cycle phase and finite, nonnegative stride and lift');
    }
    const usedLift = Math.min(lift, 0.10);
    const turn = phase % 1;
    let usedStride = stride;
    for (const [side, leg] of Object.entries(legs)) {
      const limit = (leg.lengths[0] + leg.lengths[1]) * (1 - 1e-6);
      const belowHip = leg.start.y - leg.rest.y;
      const lateral = leg.start.x - leg.rest.x;
      const extent = Math.sqrt(limit ** 2 - belowHip ** 2 - lateral ** 2);
      const half = Math.min(stride / 2, extent);
      const angle = 2 * Math.PI * (turn + (side === 'left' ? 0 : 0.5));
      const ankle = point(leg.rest.x, leg.rest.y + usedLift * Math.max(0, Math.sin(angle)),
                          leg.start.z + half * Math.cos(angle));
      move(leg, root.localToWorld(ankle));
      usedStride = Math.min(usedStride, 2 * half);
    }
    return usedStride;
  }

  function hold(side, prop, { at = 'grip', target, rotation, elbowHint, viaElbow, nearGrip = false }) {
    if (typeof nearGrip !== 'boolean') throw new TypeError('nearGrip must be explicitly true or false');
    if (nearGrip && at !== 'grip') {
      throw new RangeError('An explicit rim or surface contact cannot be clipped');
    }
    if (nearGrip && viaElbow !== undefined) {
      throw new RangeError('An authored elbow and grip cannot be clipped');
    }
    if (!prop?.isMesh || prop.mesh !== prop || typeof prop.snap !== 'function') {
      throw new TypeError('Hold needs a prop created by createContactProp');
    }
    const position = prop.position.clone();
    const orientation = prop.quaternion.clone();
    try {
      prop.snap(at, target, rotation);
      const grip = prop.anchor('grip');
      if (viaElbow !== undefined) {
        return { point: poseArm(side, viaElbow, grip), exact: true, ratio: null,
          correction: 0, contact: prop.anchor(at) };
      }
      const outcome = move(arms[side], grip, elbowHint, nearGrip ? NEAR_PASSIVE_LIMIT : 0);
      if (!outcome.exact) prop.snap('grip', outcome.point, rotation);
      return { ...outcome, contact: prop.anchor(at) };
    } catch (error) {
      prop.position.copy(position);
      prop.quaternion.copy(orientation);
      throw error;
    }
  }

  Object.defineProperties(root, { root: { value: root }, group: { value: root } });
  return Object.assign(root, {
    fit, anchor, walk, hold, poseArm, lookAtFace, setHeadAngles, attachToHead,
    reach: (side, grip, hint) => move(arms[side], grip, hint).point,
    plant: (side, ankle, hint) => move(legs[side], ankle, hint).point,
    plantNear: (side, ankle, hint) => move(legs[side], ankle, hint, NEAR_GAIT_LIMIT),
    settleArm: (side, grip, hint) => move(arms[side], grip, hint, NEAR_PASSIVE_LIMIT),
  });
}

function vessel(profile, radius, gripY) {
  return {
    geometry: new THREE.LatheGeometry(profile.map(([x, y]) => new THREE.Vector2(x, y)), 20),
    points: { grip: point(0, gripY), frontRim: point(0, 0.5, radius), backRim: point(0, 0.5, -radius) },
    gray: 0xd6d6d6,
  };
}

const PROPS = {
  stemGlass: vessel([
    [0, -0.5], [0.23, -0.5], [0.23, -0.46], [0.05, -0.46], [0.05, -0.02],
    [0.13, 0.02], [0.24, 0.22], [0.27, 0.5], [0.23, 0.5], [0.2, 0.22], [0.08, 0.08], [0, 0.08],
  ], 0.27, -0.24),
  tumbler: vessel([
    [0, -0.5], [0.27, -0.5], [0.33, 0.5], [0.29, 0.5], [0.24, -0.43], [0, -0.43],
  ], 0.33, -0.23),
  phone: {
    geometry: new THREE.BoxGeometry(0.5, 1, 0.056),
    points: { grip: point(0, -0.21, -0.028), screen: point(0, 0, 0.028) },
    gray: 0x232323,
  },
};

// Each prop is one plain mesh. Snap one named point to a world-space contact
// at the supplied or current orientation, then read the grip from that transform.
export function createContactProp(scene, { id, kind, gray, color, metricHeight }) {
  if (!Object.hasOwn(PROPS, kind) || !Number.isFinite(metricHeight) || metricHeight <= 0) {
    throw new TypeError('createContactProp requires kind stemGlass, tumbler or phone and a positive ' +
      `metricHeight in world units. Received kind=${kind}, metricHeight=${metricHeight}`);
  }
  const shape = PROPS[kind];
  const material = color === undefined ? grayMaterial(gray ?? shape.gray) : flatMaterial(color);
  const mesh = new THREE.Mesh(shape.geometry, material);
  mesh.userData.editObject = id;
  mesh.scale.setScalar(metricHeight);
  scene.add(mesh);

  function local(name) {
    if (!Object.hasOwn(shape.points, name)) throw new TypeError(`Unknown prop anchor: ${name}`);
    return shape.points[name].clone();
  }

  Object.defineProperty(mesh, 'mesh', { value: mesh });
  return Object.assign(mesh, {
    anchor: (name) => mesh.localToWorld(local(name)),
    snap(nameOrPoint, pointOrRotation, explicitRotation) {
      const gripOnly = nameOrPoint?.isVector3 === true;
      const name = gripOnly ? 'grip' : nameOrPoint;
      const worldPoint = gripOnly ? nameOrPoint : pointOrRotation;
      const requestedRotation = gripOnly ? pointOrRotation : explicitRotation;
      const rotation = requestedRotation === undefined ? mesh.quaternion : requestedRotation;
      if (!worldPoint?.isVector3 || !rotation?.isQuaternion
          || ![worldPoint.x, worldPoint.y, worldPoint.z, rotation.lengthSq()].every(Number.isFinite)
          || Math.abs(rotation.lengthSq() - 1) > 1e-6) {
        throw new TypeError('Snap a prop with a finite world point and a unit quaternion');
      }
      const offset = local(name).multiply(mesh.scale).applyQuaternion(rotation);
      mesh.quaternion.copy(rotation);
      const contact = worldPoint.clone();
      if (mesh.parent) mesh.parent.worldToLocal(contact);
      mesh.position.copy(contact).sub(offset);
    },
  });
}
