import * as THREE from './three.module.js';

// Add and tag the returned mesh, then update it with ordered world-space rows.
// Keep the point count and winding consistent across all cross-sections.
export function createRibbon({sectionCount, pointsPerSection = 2, material}) {
  const vertexCount = sectionCount * pointsPerSection;
  if (!Number.isInteger(sectionCount) || sectionCount < 2
      || !Number.isInteger(pointsPerSection) || pointsPerSection < 2
      || vertexCount > 65536 || !material?.isMaterial) {
    throw new TypeError('createRibbon needs a material and an indexed grid with at least two rows and columns');
  }
  const geometry = new THREE.BufferGeometry();
  const positions = new THREE.BufferAttribute(new Float32Array(vertexCount * 3), 3)
    .setUsage(THREE.DynamicDrawUsage);
  geometry.setAttribute('position', positions);
  geometry.setAttribute('normal', new THREE.BufferAttribute(new Float32Array(vertexCount * 3), 3)
    .setUsage(THREE.DynamicDrawUsage));

  const indices = new Uint16Array((sectionCount - 1) * (pointsPerSection - 1) * 6);
  let cursor = 0;
  for (let row = 0; row < sectionCount - 1; row++) {
    for (let column = 0; column < pointsPerSection - 1; column++) {
      const a = row * pointsPerSection + column;
      const b = a + pointsPerSection;
      indices.set([a, a + 1, b, a + 1, b + 1, b], cursor);
      cursor += 6;
    }
  }
  geometry.setIndex(new THREE.BufferAttribute(indices, 1));

  const mesh = new THREE.Mesh(geometry, material);
  const inverse = new THREE.Matrix4();
  const local = new THREE.Vector3();

  function update(sections) {
    if (!Array.isArray(sections) || sections.length !== sectionCount) {
      throw new TypeError('Use the declared number of ribbon cross-sections');
    }
    for (const section of sections) {
      if (!Array.isArray(section) || section.length !== pointsPerSection) {
        throw new TypeError('Keep the declared number of points in every ribbon cross-section');
      }
      for (const point of section) {
        if (!point?.isVector3 || ![point.x, point.y, point.z].every(Number.isFinite)) {
          throw new TypeError('Ribbon coordinates must be finite world-space Vector3s');
        }
      }
    }
    mesh.updateWorldMatrix(true, false);
    const determinant = mesh.matrixWorld.determinant();
    if (!Number.isFinite(determinant) || determinant === 0) {
      throw new RangeError('Ribbon mesh needs an invertible world transform');
    }
    inverse.copy(mesh.matrixWorld).invert();
    let vertex = 0;
    for (const section of sections) {
      for (const point of section) {
        local.copy(point).applyMatrix4(inverse);
        positions.setXYZ(vertex++, local.x, local.y, local.z);
      }
    }
    positions.needsUpdate = true;
    geometry.computeVertexNormals();
    geometry.computeBoundingSphere();
    return mesh;
  }

  return {mesh, update};
}
