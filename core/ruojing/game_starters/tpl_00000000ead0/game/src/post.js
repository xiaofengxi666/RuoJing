// 后期：HDR 离屏渲染 → 亮部提取 → 多级降采样泛光 → 合成（色调映射、饱和度、暖色调、暗角）。
// 只依赖 three 核心，不引入 addons。关闭时（低画质）直接渲染到屏幕。
import * as THREE from 'three';

const VERT = /* glsl */`varying vec2 vUv; void main() { vUv = uv; gl_Position = vec4(position.xy, 0.0, 1.0); }`;

const BRIGHT = /* glsl */`
uniform sampler2D tSource; uniform float uThreshold; varying vec2 vUv;
void main() {
  vec3 c = texture2D(tSource, vUv).rgb;
  float l = max(c.r, max(c.g, c.b));
  float k = smoothstep(uThreshold, uThreshold + 0.6, l);
  gl_FragColor = vec4(min(c * k, vec3(24.0)), 1.0);
}`;

// 13 点降采样（来自 CoD:AW 的做法），抑制闪烁。
const DOWN = /* glsl */`
uniform sampler2D tSource; uniform vec2 uTexel; varying vec2 vUv;
vec3 s(vec2 o) { return texture2D(tSource, vUv + o * uTexel).rgb; }
void main() {
  vec3 c = s(vec2(0.0)) * 0.125;
  c += (s(vec2(-1.0, -1.0)) + s(vec2(1.0, -1.0)) + s(vec2(-1.0, 1.0)) + s(vec2(1.0, 1.0))) * 0.125;
  c += (s(vec2(-2.0, 0.0)) + s(vec2(2.0, 0.0)) + s(vec2(0.0, -2.0)) + s(vec2(0.0, 2.0))) * 0.0625;
  c += (s(vec2(-2.0, -2.0)) + s(vec2(2.0, -2.0)) + s(vec2(-2.0, 2.0)) + s(vec2(2.0, 2.0))) * 0.03125;
  gl_FragColor = vec4(c, 1.0);
}`;

const UP = /* glsl */`
uniform sampler2D tSource; uniform vec2 uTexel; uniform float uRadius; varying vec2 vUv;
vec3 s(vec2 o) { return texture2D(tSource, vUv + o * uTexel * uRadius).rgb; }
void main() {
  vec3 c = s(vec2(0.0)) * 4.0;
  c += (s(vec2(-1.0, 0.0)) + s(vec2(1.0, 0.0)) + s(vec2(0.0, -1.0)) + s(vec2(0.0, 1.0))) * 2.0;
  c += s(vec2(-1.0, -1.0)) + s(vec2(1.0, -1.0)) + s(vec2(-1.0, 1.0)) + s(vec2(1.0, 1.0));
  gl_FragColor = vec4(c / 16.0, 1.0);
}`;

const COMPOSITE = /* glsl */`
#include <common>
uniform sampler2D tScene; uniform sampler2D tBloom;
uniform float uBloom; uniform float uSaturation; uniform float uVignette; uniform vec3 uLift; uniform vec3 uGain;
varying vec2 vUv;
void main() {
  vec3 c = texture2D(tScene, vUv).rgb + texture2D(tBloom, vUv).rgb * uBloom;
  // 分离调色：暗部偏冷、亮部偏暖，参考图 2 的阳光感。
  float l = dot(c, vec3(0.2126, 0.7152, 0.0722));
  c = c * mix(uLift, uGain, smoothstep(0.02, 0.9, l));
  c = mix(vec3(l), c, uSaturation);
  vec2 d = vUv - 0.5;
  c *= 1.0 - uVignette * smoothstep(0.32, 0.86, length(d * vec2(1.12, 1.0)));
  gl_FragColor = vec4(max(c, 0.0), 1.0);
  #include <tonemapping_fragment>
  #include <colorspace_fragment>
}`;

export function createPost(renderer) {
  const quad = new THREE.Mesh(new THREE.PlaneGeometry(2, 2));
  quad.frustumCulled = false;
  const scene = new THREE.Scene();
  scene.add(quad);
  const camera = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);
  const target = (samples = 0, depthBuffer = false) => new THREE.WebGLRenderTarget(1, 1, { type: THREE.HalfFloatType, samples, depthBuffer });
  const sceneTarget = target(2, true);
  const levels = 5, down = Array.from({ length: levels }, () => target()), up = Array.from({ length: levels - 1 }, () => target());
  const pass = (fragmentShader, uniforms, extra = {}) => new THREE.ShaderMaterial({ vertexShader: VERT, fragmentShader, uniforms,
    depthTest: false, depthWrite: false, ...extra });
  const bright = pass(BRIGHT, { tSource: { value: null }, uThreshold: { value: 0.92 } });
  const downMaterial = pass(DOWN, { tSource: { value: null }, uTexel: { value: new THREE.Vector2() } });
  const upMaterial = pass(UP, { tSource: { value: null }, uTexel: { value: new THREE.Vector2() }, uRadius: { value: 1 } },
    { blending: THREE.AdditiveBlending });
  const copyMaterial = pass(UP, { tSource: { value: null }, uTexel: { value: new THREE.Vector2() }, uRadius: { value: 1 } });
  const composite = pass(COMPOSITE, {
    tScene: { value: sceneTarget.texture }, tBloom: { value: null }, uBloom: { value: 0.26 }, uSaturation: { value: 1.24 },
    uVignette: { value: 0.22 }, uLift: { value: new THREE.Vector3(0.9, 0.96, 1.08) }, uGain: { value: new THREE.Vector3(1.06, 1.01, 0.9) },
  }, { toneMapped: true });

  let enabled = true, width = 1, height = 1;
  const draw = (material, output) => {
    quad.material = material;
    renderer.setRenderTarget(output);
    renderer.render(scene, camera);
  };
  return {
    uniforms: composite.uniforms,
    get enabled() { return enabled; },
    // samples：场景目标的多重采样数；0 时只做泛光与调色，不做多重采样抗锯齿。
    setEnabled(value, samples = 2) {
      enabled = value;
      if (samples !== sceneTarget.samples) { sceneTarget.samples = samples; sceneTarget.depthBuffer = true; sceneTarget.dispose(); }
    },
    setSize(w, h) {
      width = Math.max(1, Math.floor(w)); height = Math.max(1, Math.floor(h));
      sceneTarget.setSize(width, height);
      for (let i = 0; i < levels; i++) {
        const dw = Math.max(1, width >> (i + 1)), dh = Math.max(1, height >> (i + 1));
        down[i].setSize(dw, dh);
        if (i < levels - 1) up[i].setSize(dw, dh);
      }
    },
    render(world, view) {
      if (!enabled) { renderer.setRenderTarget(null); renderer.render(world, view); return; }
      renderer.setRenderTarget(sceneTarget);
      renderer.render(world, view);
      const autoClear = renderer.autoClear;
      bright.uniforms.tSource.value = sceneTarget.texture;
      draw(bright, down[0]);
      for (let i = 1; i < levels; i++) {
        downMaterial.uniforms.tSource.value = down[i - 1].texture;
        downMaterial.uniforms.uTexel.value.set(1 / down[i - 1].width, 1 / down[i - 1].height);
        draw(downMaterial, down[i]);
      }
      // 自下而上：先拷贝本级，再叠加更小一级的放大结果。
      let source = down[levels - 1];
      for (let i = levels - 2; i >= 0; i--) {
        copyMaterial.uniforms.tSource.value = down[i].texture;
        copyMaterial.uniforms.uTexel.value.set(1 / down[i].width, 1 / down[i].height);
        draw(copyMaterial, up[i]);
        renderer.autoClear = false;
        upMaterial.uniforms.tSource.value = source.texture;
        upMaterial.uniforms.uTexel.value.set(1 / source.width, 1 / source.height);
        draw(upMaterial, up[i]);
        renderer.autoClear = autoClear;
        source = up[i];
      }
      composite.uniforms.tBloom.value = source.texture;
      draw(composite, null);
    },
  };
}
