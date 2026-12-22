import * as THREE from './three.module.js';

const passes = new WeakMap();
const apertureSamples = [
  [0, 0], [1, 0], [0.5, Math.sqrt(3) / 2], [-0.5, Math.sqrt(3) / 2],
  [-1, 0], [-0.5, -Math.sqrt(3) / 2], [0.5, -Math.sqrt(3) / 2],
];
const shutterSamples = 5;
const vertexShader = `
varying vec2 sampleUV;
void main() {
  sampleUV = uv;
  gl_Position = vec4(position.xy, 0.0, 1.0);
}
`;

export function classifyDepthOfFieldPass(scene, renderer, renderTarget) {
  const entry = passes.get(renderer);
  if (!entry) return null;
  if (scene === entry.scene && renderTarget === entry.sample) return 'sample';
  if (scene === entry.composite && renderTarget === null) return 'composite';
  return null;
}

function createExposureAccumulator(renderer, scene, width, height, samples) {
  const targetOptions = { type: THREE.HalfFloatType, colorSpace: THREE.LinearSRGBColorSpace };
  const sample = new THREE.WebGLRenderTarget(width, height, { ...targetOptions, samples: 4 });
  const average = new THREE.WebGLRenderTarget(width, height, { ...targetOptions, depthBuffer: false });
  const quadCamera = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);
  const composite = new THREE.Scene();
  const add = new THREE.ShaderMaterial({
    vertexShader,
    fragmentShader: `
uniform sampler2D sourceTexture;
varying vec2 sampleUV;
void main() {
  gl_FragColor = vec4(texture2D(sourceTexture, sampleUV).rgb / ${samples}.0, 1.0);
}
`,
    uniforms: { sourceTexture: { value: sample.texture } },
    transparent: true,
    depthTest: false,
    depthWrite: false,
    toneMapped: false,
    blending: THREE.CustomBlending,
    blendEquation: THREE.AddEquation,
    blendSrc: THREE.OneFactor,
    blendDst: THREE.OneFactor,
  });
  const present = new THREE.ShaderMaterial({
    vertexShader,
    fragmentShader: `
uniform sampler2D sourceTexture;
varying vec2 sampleUV;
void main() {
  gl_FragColor = vec4(texture2D(sourceTexture, sampleUV).rgb, 1.0);
  #include <tonemapping_fragment>
  #include <colorspace_fragment>
}
`,
    uniforms: { sourceTexture: { value: average.texture } },
    depthTest: false,
    depthWrite: false,
  });
  const quad = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), present);
  quad.frustumCulled = false;
  composite.add(quad);
  passes.set(renderer, { scene, sample, composite });
  const clearColor = new THREE.Color();

  function capture(sampleCamera) {
    const previousTarget = renderer.getRenderTarget();
    renderer.getClearColor(clearColor);
    const previousAlpha = renderer.getClearAlpha();
    quad.material = add;
    try {
      renderer.setRenderTarget(average);
      renderer.setClearColor(0, 1);
      renderer.clear(true, false, false);
      for (let index = 0; index < samples; index++) {
        const camera = sampleCamera(index);
        renderer.setRenderTarget(sample);
        renderer.setClearColor(0, 1);
        renderer.clear(true, true, true);
        renderer.render(scene, camera);
        renderer.setRenderTarget(average);
        renderer.render(composite, quadCamera);
      }
    } finally {
      quad.material = present;
      renderer.setRenderTarget(previousTarget);
      renderer.setClearColor(clearColor, previousAlpha);
    }
  }

  function dispose() {
    passes.delete(renderer);
    sample.dispose();
    average.dispose();
    quad.geometry.dispose();
    add.dispose();
    present.dispose();
  }

  return { capture, render: () => renderer.render(composite, quadCamera), dispose };
}

export function createDepthOfField(renderer, scene, camera, width, height, options) {
  if (options === undefined) return null;
  const apertureRadius = options?.apertureRadius;
  if (!Number.isFinite(apertureRadius) || apertureRadius < 0) {
    throw new TypeError('Depth of field needs a finite, nonnegative apertureRadius');
  }
  if (apertureRadius === 0) return null;
  if (!renderer.extensions.has('EXT_color_buffer_float')) {
    throw new Error('Depth of field needs linear half-float rendering support');
  }

  const lens = camera.clone(false);
  lens.matrixAutoUpdate = false;
  lens.matrixWorldAutoUpdate = false;
  const accumulator = createExposureAccumulator(renderer, scene, width, height, apertureSamples.length);

  function capture() {
    const focusDepth = camera.focus;
    if (!Number.isFinite(focusDepth) || focusDepth <= 0) {
      throw new RangeError('Depth of field needs positive camera.focus in view-axis units');
    }
    camera.updateWorldMatrix(true, false);
    const base = camera.matrixWorld.elements;
    lens.layers.mask = camera.layers.mask;
    lens.near = camera.near;
    lens.far = camera.far;
    accumulator.capture(index => {
      const [x, y] = apertureSamples[index];
      const dx = x * apertureRadius;
      const dy = y * apertureRadius;
      lens.matrixWorld.copy(camera.matrixWorld);
      const pose = lens.matrixWorld.elements;
      pose[12] += base[0] * dx + base[4] * dy;
      pose[13] += base[1] * dx + base[5] * dy;
      pose[14] += base[2] * dx + base[6] * dy;
      lens.matrixWorldInverse.copy(lens.matrixWorld).invert();
      lens.projectionMatrix.copy(camera.projectionMatrix);
      const projection = lens.projectionMatrix.elements;
      // Shift the view along the aperture while keeping the focus plane fixed.
      projection[8] -= projection[0] * dx / focusDepth;
      projection[9] -= projection[5] * dy / focusDepth;
      lens.projectionMatrixInverse.copy(lens.projectionMatrix).invert();
      return lens;
    });
  }

  return { apertureRadius, capture, render: accumulator.render, dispose: accumulator.dispose };
}

export function createTemporalShutter(renderer, scene, width, height, shutterFraction) {
  if (!renderer.extensions.has('EXT_color_buffer_float')) {
    throw new Error('Motion blur needs linear half-float rendering support');
  }
  const accumulator = createExposureAccumulator(renderer, scene, width, height, shutterSamples);

  function capture(frame, lastFrame, sampleCamera) {
    // Keep a full exposure inside the clip at both ends. Padding seeks are
    // clamped to the same last frame by the stage before computing this window.
    const width = Math.min(shutterFraction, lastFrame);
    const start = Math.min(Math.max(0, frame - width / 2), lastFrame - width);
    const step = width / shutterSamples;
    accumulator.capture(index => sampleCamera(start + (index + 0.5) * step));
  }

  return { capture, render: accumulator.render, dispose: accumulator.dispose };
}
