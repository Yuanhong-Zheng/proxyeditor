// The controller fills settings from the frozen target timeline before staging.
import * as THREE from './three.module.js';
import { createDepthOfField, createTemporalShutter } from './depth_of_field.js';

const settings = /* @V3_SETTINGS@ */ null;
const UNIT_Y = new THREE.Vector3(0, 1, 0);

// x and y use the complete frame and may extend outside it. Depth is camera-space -Z.
export function worldAt(camera, x, y, depth) {
  if (!camera?.isPerspectiveCamera || ![x, y, depth].every(Number.isFinite)) {
    throw new TypeError('worldAt needs a PerspectiveCamera and finite x, y and depth');
  }
  if (depth <= 0) {
    throw new RangeError(`worldAt needs positive distance from the camera along its view axis, received depth=${depth}`);
  }
  const {width, height, active_rect: rect} = settings;
  camera.aspect = rect.width / rect.height;
  camera.updateProjectionMatrix();
  const point = new THREE.Vector3(
    2 * (x * width - rect.x) / rect.width - 1,
    1 - 2 * (y * height - rect.y) / rect.height,
    0,
  ).applyMatrix4(camera.projectionMatrixInverse);
  point.multiplyScalar(depth / -point.z);
  return camera.localToWorld(point);
}

// Fit centered, unit-height geometry along local Y between two world-space Vector3s.
export function placeSegment(mesh, start, end) {
  if (!mesh?.isObject3D || !start?.isVector3 || !end?.isVector3
      || ![start.x, start.y, start.z, end.x, end.y, end.z].every(Number.isFinite)) {
    throw new TypeError('placeSegment needs a scene object and two finite world-space Vector3 values');
  }
  const localStart = start.clone();
  const localEnd = end.clone();
  if (mesh.parent) {
    mesh.parent.worldToLocal(localStart);
    mesh.parent.worldToLocal(localEnd);
  }
  mesh.position.copy(localStart).lerp(localEnd, 0.5);
  const direction = localEnd.sub(localStart);
  mesh.scale.y = direction.length();
  mesh.quaternion.identity();
  if (mesh.scale.y > 0) {
    mesh.quaternion.setFromUnitVectors(UNIT_Y, direction.multiplyScalar(1 / mesh.scale.y));
  }
  return mesh;
}

// Pin the lowest landmark at full-frame (x, bottom) and match the projected top.
// Perspective can shift the top horizontally. Keep the actor's own local Y axis.
export function fitScreenHeight(actor, camera, {x, top, bottom, depth, localTop = 1, localBottom = 0}) {
  if (!actor?.isObject3D || ![x, top, bottom, depth, localTop, localBottom].every(Number.isFinite)
      || top >= bottom || localTop <= localBottom) {
    throw new TypeError('fitScreenHeight needs a finite ordered screen span and a positive local span');
  }

  const foot = worldAt(camera, x, bottom, depth);
  const {height, active_rect: rect} = settings;
  const targetY = 1 - 2 * (top * height - rect.y) / rect.height;
  const axisInParent = UNIT_Y.clone().applyQuaternion(actor.quaternion);
  const axisWorld = new THREE.Vector4(axisInParent.x, axisInParent.y, axisInParent.z, 0);
  if (actor.parent) {
    actor.parent.updateWorldMatrix(true, false);
    axisWorld.applyMatrix4(actor.parent.matrixWorld);
  }

  camera.updateWorldMatrix(true, false);
  const footClip = new THREE.Vector4(foot.x, foot.y, foot.z, 1)
    .applyMatrix4(camera.matrixWorldInverse).applyMatrix4(camera.projectionMatrix);
  const axisClip = axisWorld.applyMatrix4(camera.matrixWorldInverse).applyMatrix4(camera.projectionMatrix);
  // Solve (footClip.y + span * axisClip.y) / (footClip.w + span * axisClip.w) == targetY.
  const span = (targetY * footClip.w - footClip.y) / (axisClip.y - targetY * axisClip.w);
  const scale = span / (localTop - localBottom);
  if (!Number.isFinite(scale) || scale <= 0 || footClip.w + span * axisClip.w <= 0) {
    throw new RangeError('The projected span is incompatible with the actor up axis');
  }

  const footInParent = actor.parent ? actor.parent.worldToLocal(foot) : foot;
  actor.scale.setScalar(scale);
  actor.position.copy(footInParent).addScaledVector(axisInParent, -localBottom * scale);
  actor.updateWorldMatrix(false, false);
  return actor;
}

// Fit existing unit-height meshes through an ordered chain. Points are in
// world space unless relativeTo supplies a shared local frame for every point.
export function placeChain({segments, markers = [], overlap = 0, relativeTo = null}, points) {
  if (!Array.isArray(segments) || !segments.length || !segments.every(segment => segment?.isObject3D)
      || !Array.isArray(points) || points.length !== segments.length + 1
      || !points.every(point => point?.isVector3 && [point.x, point.y, point.z].every(Number.isFinite))
      || !Array.isArray(markers) || markers.length > points.length
      || !markers.every(marker => marker == null || marker.isObject3D)
      || (relativeTo !== null && !relativeTo?.isObject3D)
      || !Number.isFinite(overlap) || overlap < 0) {
    throw new TypeError('placeChain needs finite points, one more point than segment, and nonnegative overlap');
  }

  const worldPoints = relativeTo ? points.map(point => relativeTo.localToWorld(point.clone())) : points;
  const lengths = segments.map((_, index) => worldPoints[index].distanceTo(worldPoints[index + 1]));
  for (const [index, segment] of segments.entries()) {
    const start = worldPoints[index].clone();
    const end = worldPoints[index + 1].clone();
    if (overlap > 0) {
      const direction = end.clone().sub(start).normalize();
      if (index > 0) {
        const startOverlap = Math.min(overlap, 0.2 * Math.min(lengths[index - 1], lengths[index]));
        start.addScaledVector(direction, -startOverlap);
      }
      if (index < segments.length - 1) {
        const endOverlap = Math.min(overlap, 0.2 * Math.min(lengths[index], lengths[index + 1]));
        end.addScaledVector(direction, endOverlap);
      }
    }
    placeSegment(segment, start, end);
  }

  for (const [index, marker] of markers.entries()) {
    if (!marker) continue;
    const point = worldPoints[index].clone();
    marker.position.copy(marker.parent ? marker.parent.worldToLocal(point) : point);
  }
}

// Interpolate scalar or equal-length numeric array values at ascending frame keys.
export function sampleTrack(frame, keys) {
  if (!Number.isFinite(frame) || !Array.isArray(keys) || keys.length === 0) {
    throw new TypeError('sampleTrack needs a finite frame and a nonempty track');
  }
  const first = keys[0]?.[1];
  const array = Array.isArray(first);
  if (keys.some((key, index) =>
    !Array.isArray(key) || key.length !== 2 || !Number.isFinite(key[0])
    || (index > 0 && key[0] <= keys[index - 1][0])
    || (array
      ? (!Array.isArray(key[1]) || !first.length || key[1].length !== first.length
        || !Array.from(key[1]).every(Number.isFinite))
      : !Number.isFinite(key[1]))
  )) {
    throw new TypeError('Track keys must be strictly increasing [frame, scalar or numeric array] pairs');
  }
  const upper = keys.findIndex(([at]) => at > frame);
  if (upper <= 0) {
    const value = keys[upper === 0 ? 0 : keys.length - 1][1];
    return array ? value.slice() : value;
  }
  const [left, a] = keys[upper - 1];
  const [right, b] = keys[upper];
  const weight = (frame - left) / (right - left);
  return array ? a.map((value, index) => THREE.MathUtils.lerp(value, b[index], weight))
    : THREE.MathUtils.lerp(a, b, weight);
}

export function install({
  scene, camera, update, toneMapping = THREE.NoToneMapping, toneMappingExposure = 1,
  depthOfField, motionBlur,
}) {
  if (!scene?.isScene || !camera?.isPerspectiveCamera || typeof update !== 'function') {
    throw new TypeError('install needs a Three.js scene, PerspectiveCamera, and synchronous update(t, frame)');
  }
  if (window.reconstruction || document.querySelector('canvas')) {
    throw new Error('Call install once and let the scene runtime own the canvas');
  }
  const shutterFraction = motionBlur?.shutterFraction;
  if (motionBlur !== undefined
      && (!Number.isFinite(shutterFraction) || shutterFraction < 0 || shutterFraction > 1)) {
    throw new RangeError('Motion blur needs a finite shutterFraction from 0 to 1');
  }
  if (shutterFraction > 0 && depthOfField?.apertureRadius > 0) {
    throw new RangeError('A scene may enable only one of motion blur and depth of field');
  }
  const {width, height, fps, target_original_frame_count, active_rect} = settings;
  const {x, y, width: activeWidth, height: activeHeight} = active_rect;
  const bottom = height - y - activeHeight;
  const last = target_original_frame_count - 1;
  const renderer = new THREE.WebGLRenderer({antialias: true, alpha: false});
  renderer.setPixelRatio(1);
  renderer.setSize(width, height);
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = toneMapping;
  renderer.toneMappingExposure = toneMappingExposure;
  renderer.autoClear = false;
  const optics = createDepthOfField(renderer, scene, camera, activeWidth, activeHeight, depthOfField);
  const shutter = shutterFraction > 0
    ? createTemporalShutter(renderer, scene, activeWidth, activeHeight, shutterFraction)
    : null;
  document.body.appendChild(renderer.domElement);
  const position = new THREE.Vector3();
  const quaternion = new THREE.Quaternion();

  function setFrame(frame) {
    update(frame / fps, frame);
    camera.aspect = activeWidth / activeHeight;
    camera.updateProjectionMatrix();
    return camera;
  }

  function seek(seconds) {
    if (!Number.isFinite(seconds)) throw new TypeError('Seek time must be finite');
    const frame = Math.min(last, Math.max(0, Math.round(seconds * fps)));
    if (shutter) {
      try {
        shutter.capture(frame, last, setFrame);
      } finally {
        setFrame(frame);
        if (scene.matrixWorldAutoUpdate) scene.updateMatrixWorld();
        camera.updateWorldMatrix(true, false);
      }
    } else {
      setFrame(frame);
      optics?.capture();
    }
    renderer.setScissorTest(false);
    renderer.setViewport(0, 0, width, height);
    renderer.setClearColor(0x000000, 1);
    renderer.clear(true, true, true);
    renderer.setViewport(x, bottom, activeWidth, activeHeight);
    renderer.setScissor(x, bottom, activeWidth, activeHeight);
    renderer.setScissorTest(true);
    if (shutter) shutter.render();
    else if (optics) optics.render();
    else renderer.render(scene, camera);
  }

  window.reconstruction = Object.freeze({
    seek,
    pause() {},
    getCameraState() {
      return {
        position: camera.getWorldPosition(position).toArray(),
        quaternion: camera.getWorldQuaternion(quaternion).toArray(),
        fov: camera.fov,
        ...(optics ? { focusDepth: camera.focus, apertureRadius: optics.apertureRadius } : {}),
        ...(shutter ? { shutterFraction } : {}),
      };
    },
  });
  try {
    seek(0);
  } catch (error) {
    optics?.dispose();
    shutter?.dispose();
    throw error;
  }
}
