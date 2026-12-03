// 建筑遮挡淡出：挡在镜头与法师之间的像素按 4×4 抖动表逐步镂空。
// 只改颜色通道，阴影贴图用的深度材质不受影响，所以建筑的影子保持完整。
import * as THREE from 'three';

export const fadeUniforms = {
  fadeEye: { value: new THREE.Vector3() },
  fadeFocus: { value: new THREE.Vector3() },
  fadeRadius: { value: 1.45 },
  fadeFloor: { value: 0.55 },
  fadeAmount: { value: 0 },
};

const vertexDecl = 'varying vec3 vFadeWorld;\n';
const vertexBody = `
  vec4 fadeWorld = vec4(transformed, 1.0);
  #ifdef USE_INSTANCING
    fadeWorld = instanceMatrix * fadeWorld;
  #endif
  vFadeWorld = (modelMatrix * fadeWorld).xyz;`;
const fragmentDecl = `varying vec3 vFadeWorld;
uniform vec3 fadeEye, fadeFocus;
uniform float fadeRadius, fadeFloor, fadeAmount;
float fadeBayer(vec2 p) {
  vec2 q = mod(floor(p), 4.0);
  float a = mod(q.x, 2.0), b = mod(q.y, 2.0), c = floor(q.x / 2.0), d = floor(q.y / 2.0);
  return (8.0 * mod(a + b, 2.0) + 4.0 * b + 2.0 * mod(c + d, 2.0) + d + 0.5) / 16.0;
}
`;
const fragmentBody = `
  if (fadeAmount > 0.0) {
    vec3 fadeSeg = fadeFocus - fadeEye;
    float fadeLen = length(fadeSeg);
    vec3 fadeDir = fadeSeg / fadeLen, fadeRel = vFadeWorld - fadeEye;
    float fadeT = dot(fadeRel, fadeDir);
    // 以镜头为顶点的锥体：屏幕上围绕法师的一圈区域。
    float fadeR = max(0.35, fadeRadius * fadeT / fadeLen);
    float fadeD = length(fadeRel - fadeDir * fadeT);
    float fadeMask = (1.0 - smoothstep(fadeR * 0.55, fadeR, fadeD))
      * smoothstep(fadeLen - 0.45, fadeLen - 1.4, fadeT) * step(0.3, fadeT)
      * smoothstep(fadeFloor, fadeFloor + 0.5, vFadeWorld.y) * fadeAmount;
    if (fadeMask * 0.88 > fadeBayer(gl_FragCoord.xy)) discard;
  }`;

const patched = new WeakSet();
export function makeFadeable(material) {
  if (!material || patched.has(material)) return;
  if (!(material.isMeshStandardMaterial || material.isMeshLambertMaterial)) return;
  patched.add(material);
  const previous = material.onBeforeCompile, previousKey = material.customProgramCacheKey;
  material.onBeforeCompile = (shader, renderer) => {
    previous?.call(material, shader, renderer);
    Object.assign(shader.uniforms, fadeUniforms);
    shader.vertexShader = vertexDecl + shader.vertexShader.replace('#include <project_vertex>', `#include <project_vertex>${vertexBody}`);
    shader.fragmentShader = fragmentDecl + shader.fragmentShader.replace('#include <clipping_planes_fragment>', `#include <clipping_planes_fragment>${fragmentBody}`);
  };
  const base = previousKey === THREE.Material.prototype.customProgramCacheKey ? null : previousKey;
  material.customProgramCacheKey = () => (base ? base.call(material) : '') + '|fade';
  material.needsUpdate = true;
}

export function makeTreeFadeable(root) {
  root.traverse(child => {
    if (!child.isMesh || child.isSkinnedMesh) return;
    for (const material of Array.isArray(child.material) ? child.material : [child.material]) makeFadeable(material);
  });
}

// 每帧调用：focus 为法师胸口高度，floor 为脚下地面高度。
export function updateFade(camera, focus, floorY, amount, dt) {
  fadeUniforms.fadeEye.value.copy(camera.position);
  fadeUniforms.fadeFocus.value.copy(focus);
  fadeUniforms.fadeFloor.value = floorY + 0.55;
  fadeUniforms.fadeAmount.value = THREE.MathUtils.damp(fadeUniforms.fadeAmount.value, amount, 6, dt);
}
