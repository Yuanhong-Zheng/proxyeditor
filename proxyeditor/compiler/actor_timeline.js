import * as THREE from './three.module.js';
import { createContactProp, createUprightPerson } from './pose_geometry.js';
import { sampleTrack, worldAt } from './stage_runtime.js';

const UP = new THREE.Vector3(0, 1, 0);
const UPRIGHT = new THREE.Quaternion();

function grayRgb(gray) {
  return gray === undefined ? undefined : gray * 0x010101;
}

function paletteRgb(color) {
  return color === undefined ? undefined : Number.parseInt(color.slice(1), 16);
}

function unwrapYaw(keys) {
  let previous = keys[0][1][4];
  let offset = 0;
  return keys.map(([frame, [x, top, bottom, depth, yaw, pitch]]) => {
    const step = yaw - previous;
    if (step > Math.PI) offset -= 2 * Math.PI;
    if (step < -Math.PI) offset += 2 * Math.PI;
    previous = yaw;
    return [frame, [x, top, bottom, depth, yaw + offset, pitch]];
  });
}

function bracket(keys, frame) {
  const upper = keys.findIndex(key => key.frame > frame);
  if (upper <= 0) {
    const key = keys[upper === 0 ? 0 : keys.length - 1];
    return [key, key, 0];
  }
  const from = keys[upper - 1];
  const to = keys[upper];
  return [from, to, (frame - from.frame) / (to.frame - from.frame)];
}

// Receives controller-validated tracks in full-frame screen coordinates.
// The trusted case uses an untransformed scene and a fixed perspective camera.
export function createActorTimeline(scene, camera, spec, faceDirection = false) {
  const screenPoint = ([x, y, depth]) => worldAt(camera, x, y, depth);
  const actors = new Map(spec.actors.map(actor => [
    actor.id,
    { ...actor, keys: unwrapYaw(actor.keys),
      person: createUprightPerson(scene, {
        id: actor.id, gray: grayRgb(actor.gray), faceDirection,
        colors: Object.fromEntries(Object.entries(actor.colors ?? {}).map(([part, color]) => [part, paletteRgb(color)])),
      }) },
  ]));

  // Align the two opposite vertices of the stock rims with camera right.
  // Each vessel lies in its own half-space when those vertices meet.
  camera.updateMatrixWorld();
  const right = new THREE.Vector3().setFromMatrixColumn(camera.matrixWorld, 0);
  const clinkRotation = new THREE.Quaternion().setFromAxisAngle(UP, Math.atan2(right.x, right.z));
  const clinks = new Map((spec.clinks ?? []).map(clink => [
    clink.id, { left: clink.left, point: screenPoint(clink.point) },
  ]));

  const props = spec.props.map(track => {
    const [x, top, bottom, depth] = track.size;
    const metricHeight = screenPoint([x, top, depth]).distanceTo(screenPoint([x, bottom, depth]));
    const prop = createContactProp(scene, {
      id: track.id, kind: track.kind, gray: grayRgb(track.gray), color: paletteRgb(track.color), metricHeight,
    });
    const { person } = actors.get(track.actor);
    const keys = track.keys.map(key => {
      const clink = key.mode === 'clink' ? clinks.get(key.clink) : undefined;
      const anchor = key.mode === 'clink'
        ? (clink.left === track.id ? 'frontRim' : 'backRim')
        : (key.mode === 'mouth' ? 'backRim' : 'grip');
      // Cache constant local offsets before any animation. A mutable transform
      // from the last rendered frame must never influence a cold seek.
      const offset = prop.worldToLocal(prop.anchor(anchor)).multiply(prop.scale);
      const rotation = key.rotation
        ? new THREE.Quaternion().setFromEuler(new THREE.Euler(...key.rotation))
        : undefined;
      return { ...key, offset, explicitRotation: rotation, clink, elbowWorld: screenPoint(key.elbow),
        gripWorld: key.mode === 'grip' ? screenPoint(key.point) : undefined };
    });
    return { prop, person, keys, side: track.side };
  });

  return function update(frame) {
    for (const { person, keys, gait, lowerLandmark } of actors.values()) {
      const [x, top, bottom, depth, yaw, pitch] = sampleTrack(frame, keys);
      person.fit(camera, { x, top, bottom, depth, lowerLandmark }, yaw, pitch);
      if (gait) {
        const start = keys[0][0];
        const end = keys.at(-1)[0];
        const progress = end > start ? THREE.MathUtils.clamp((frame - start) / (end - start), 0, 1) : 0;
        person.walk(gait.cycles * progress, { stride: gait.stride, lift: gait.lift });
      }
    }

    for (const { prop, person, keys, side } of props) {
      const [from, to, weight] = bracket(keys, frame);
      // Clink uses a shared horizontal orientation. A mouth key without a
      // rotation inherits its owner's yaw, and a free grip defaults upright.
      const rotationOf = key => {
        if (key.clink) return clinkRotation;
        if (key.explicitRotation) return key.explicitRotation;
        return key.mode === 'mouth' ? person.quaternion : UPRIGHT;
      };
      const rotation = rotationOf(from).clone().slerp(rotationOf(to), weight);
      const originOf = key => {
        const target = key.mode === 'mouth' ? person.anchor('mouth') : key.clink?.point ?? key.gripWorld;
        return target.clone().sub(key.offset.clone().applyQuaternion(rotation));
      };

      // Convert first and interpolate second so a change in local anchor
      // cannot introduce a position jump at the observed frame.
      prop.quaternion.copy(rotation);
      prop.position.copy(originOf(from).lerp(originOf(to), weight));
      const elbow = from.elbowWorld.clone().lerp(to.elbowWorld, weight);
      person.poseArm(side, elbow, prop.anchor('grip'));
    }
  };
}
