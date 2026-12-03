// 见习法师的骨架、蒙皮、贴图和四个动作都来自同一份 Blender 导出。
import * as THREE from 'three';
import { GLTFLoader } from '../vendor/three/addons/loaders/GLTFLoader.js';
import { clone as cloneSkinned } from '../vendor/three/addons/utils/SkeletonUtils.js';

export const HERO_HEIGHT = 2.05;

export function renderPortrait(renderer, hero, canvas) {
  const scene = new THREE.Scene();
  scene.background = new THREE.Color('#3a5a8c');
  const top = HERO_HEIGHT * 0.98, span = HERO_HEIGHT * 0.26;
  const camera = new THREE.OrthographicCamera(-span, span, span, -span, 0.1, 20);
  camera.position.set(0.9, top - span * 0.5, 4.2);
  camera.lookAt(0, top - span * 0.95, 0);
  const key = new THREE.DirectionalLight('#fff1d6', 2.6);
  key.position.set(-2, 4, 4);
  const portrait = cloneSkinned(hero);
  portrait.rotation.y = 0.2;
  scene.add(portrait, new THREE.HemisphereLight('#d6e6ff', '#8a8fa6', 1.9), key);
  const size = new THREE.Vector2();
  renderer.getSize(size);
  const ratio = renderer.getPixelRatio();
  renderer.setPixelRatio(1);
  renderer.setSize(canvas.width, canvas.height, false);
  renderer.render(scene, camera);
  canvas.getContext('2d').drawImage(renderer.domElement, 0, 0, canvas.width, canvas.height);
  renderer.setPixelRatio(ratio);
  renderer.setSize(size.x, size.y, false);
}

// 标题页立绘：把角色渲染成透明底的全身像，返回 canvas。先 2 倍超采样再缩小，边缘平滑。
export function renderCutout(renderer, hero, width = 640, height = 960) {
  const scale = 2, w = width * scale, h = height * scale;
  const target = new THREE.WebGLRenderTarget(w, h, { type: THREE.FloatType, depthBuffer: true });
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(24, width / height, 0.1, 40);
  camera.position.set(0.35, HERO_HEIGHT * 0.62, 5.6);
  camera.lookAt(0, HERO_HEIGHT * 0.5, 0);
  const key = new THREE.DirectionalLight('#fff0d4', 2.9);
  key.position.set(-2.5, 4, 3.5);
  const rim = new THREE.DirectionalLight('#bfe4ff', 3.4);
  rim.position.set(2.5, 2.5, -3.5);
  const figure = cloneSkinned(hero);
  figure.rotation.y = -0.32;
  figure.traverse(child => { if (child.material?.blending === THREE.AdditiveBlending) child.visible = false; });
  scene.add(figure, key, rim, new THREE.HemisphereLight('#e6f0ff', '#9a8f7c', 1.7));
  const previous = { target: renderer.getRenderTarget(), color: renderer.getClearColor(new THREE.Color()), alpha: renderer.getClearAlpha() };
  renderer.setRenderTarget(target);
  renderer.setClearColor(0x000000, 0);
  renderer.clear();
  renderer.render(scene, camera);
  const pixels = new Float32Array(w * h * 4);
  renderer.readRenderTargetPixels(target, 0, 0, w, h, pixels);
  renderer.setRenderTarget(previous.target);
  renderer.setClearColor(previous.color, previous.alpha);
  target.dispose();
  // 线性 → sRGB，并用柔和的肩部曲线压住高光；行序上下翻转。
  const big = document.createElement('canvas');
  big.width = w; big.height = h;
  const context = big.getContext('2d'), image = context.createImageData(w, h);
  const encode = v => { v = v * 1.15 / (1 + v * 0.15); return v <= 0.0031308 ? v * 12.92 : 1.055 * v ** (1 / 2.4) - 0.055; };
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
    const from = ((h - 1 - y) * w + x) * 4, to = (y * w + x) * 4, alpha = Math.min(1, Math.max(0, pixels[from + 3]));
    for (let k = 0; k < 3; k++) image.data[to + k] = Math.round(Math.min(1, encode(Math.max(0, pixels[from + k]) / Math.max(alpha, 1e-4))) * 255);
    image.data[to + 3] = Math.round(alpha * 255);
  }
  context.putImageData(image, 0, 0);
  const canvas = document.createElement('canvas');
  canvas.width = width; canvas.height = height;
  const small = canvas.getContext('2d');
  small.imageSmoothingQuality = 'high';
  small.drawImage(big, 0, 0, width, height);
  return canvas;
}

export async function createHero(renderer, base = './assets/') {
  const { scene: group, animations } = await new GLTFLoader().loadAsync(base + 'hero-rig.glb');
  // 卡通渲染：直射光按明暗两阶过渡，暗部偏蓝紫；高光压低，边缘留一道冷色轮廓光。
  // 只替换漫反射一项；高光仍乘 dotNL，否则掠射角处 GGX 分母趋零会爆亮。
  const toonLights = THREE.ShaderChunk.lights_physical_pars_fragment.replace(
    'reflectedLight.directDiffuse += irradiance * BRDF_Lambert( material.diffuseColor );',
    `float heroBand = smoothstep(0.02, 0.12, dotNL);
    reflectedLight.directDiffuse += mix(vec3(0.5, 0.48, 0.72), vec3(1.0), heroBand) * directLight.color * 0.92 * BRDF_Lambert( material.diffuseColor );`);
  if (toonLights === THREE.ShaderChunk.lights_physical_pars_fragment) console.warn('hero toon: shader chunk changed, toon lighting skipped');
  const skins = [];
  group.traverse(part => { if (part.isSkinnedMesh) skins.push(part); });
  for (const part of skins) {
    part.castShadow = part.receiveShadow = true;
    const material = part.material;
    if (material.map) material.map.anisotropy = Math.min(8, renderer.capabilities.getMaxAnisotropy());
    material.roughness = Math.max(material.roughness ?? 1, 0.85);
    material.metalness = 0;
    material.onBeforeCompile = shader => {
      shader.fragmentShader = shader.fragmentShader
        .replace('#include <lights_physical_pars_fragment>', toonLights)
        .replace('#include <emissivemap_fragment>', `#include <emissivemap_fragment>
        float heroRim = pow(1.0 - saturate(dot(normalize(vNormal), normalize(vViewPosition))), 4.0);
        totalEmissiveRadiance += diffuseColor.rgb * heroRim * 0.4 + vec3(0.1, 0.12, 0.2) * heroRim;`);
    };
    material.customProgramCacheKey = () => 'ruojing-hero-toon';

    // 描边：同一份蒙皮网格沿法线外扩、只画背面，颜色取贴图的深色版本。
    const ink = new THREE.MeshBasicMaterial({ map: material.map, color: '#4a3f63', side: THREE.BackSide, fog: true });
    ink.onBeforeCompile = shader => {
      shader.vertexShader = shader.vertexShader.replace('#include <project_vertex>',
        'transformed += normalize(objectNormal) * 0.0085;\n#include <project_vertex>');
    };
    ink.customProgramCacheKey = () => 'ruojing-hero-ink';
    const outline = new THREE.SkinnedMesh(part.geometry, ink);
    outline.name = part.name + ' · 描边';
    outline.bind(part.skeleton, part.bindMatrix);
    outline.castShadow = outline.receiveShadow = false;
    outline.frustumCulled = part.frustumCulled;
    part.parent.add(outline);
    outline.position.copy(part.position); outline.quaternion.copy(part.quaternion); outline.scale.copy(part.scale);
  }

  const mixer = new THREE.AnimationMixer(group);
  const clip = name => THREE.AnimationClip.findByName(animations, name);
  const idle = mixer.clipAction(clip('Idle')).play();
  const walk = mixer.clipAction(clip('Walk')).setEffectiveWeight(0).play();
  const jump = mixer.clipAction(clip('Jump')).setEffectiveWeight(0).play();
  // Cast 与其他动作共用 GLB 里的恒定轨道，转为增量前先复制关键帧。
  const castClip = THREE.AnimationUtils.makeClipAdditive(clip('Cast').clone());
  const castPose = mixer.clipAction(castClip).play();
  castPose.paused = true;
  mixer.update(0);

  const socket = group.getObjectByName('SpellOrigin');
  const orbMaterial = new THREE.MeshBasicMaterial({ color: '#ffb347', transparent: true, opacity: 0.95,
    blending: THREE.AdditiveBlending, depthWrite: false, fog: false });
  const orb = new THREE.Mesh(new THREE.IcosahedronGeometry(0.085, 2), orbMaterial);
  socket.add(orb);
  const halo = new THREE.Mesh(new THREE.SphereGeometry(0.2, 16, 12), new THREE.MeshBasicMaterial({ color: '#ffb347', transparent: true,
    opacity: 0.25, blending: THREE.AdditiveBlending, depthWrite: false, fog: false }));
  orb.add(halo);

  let stepWeight = 0, airWeight = 0, cast = 0;
  const tip = new THREE.Vector3(), glow = new THREE.Color('#ffb347');
  return {
    group,
    staffTip() { return socket.getWorldPosition(tip); },
    setSpellColor(color) { glow.set(color); },
    update(dt, { speed = 0, airborne = false, casting = false, charge = 0 }) {
      stepWeight = THREE.MathUtils.damp(stepWeight, Math.min(1, speed / 2), 10, dt);
      airWeight = THREE.MathUtils.damp(airWeight, airborne ? 1 : 0, 15, dt);
      cast = THREE.MathUtils.damp(cast, casting ? 1 : 0, 14, dt);
      idle.setEffectiveWeight((1 - stepWeight) * (1 - airWeight));
      walk.setEffectiveWeight(stepWeight * (1 - airWeight));
      walk.setEffectiveTimeScale(THREE.MathUtils.clamp(speed / 4.8, 0.45, 1.85));
      jump.setEffectiveWeight(airWeight);
      castPose.time = cast * castClip.duration;
      mixer.update(dt);
      orbMaterial.color.copy(glow).multiplyScalar(1.1 + cast * 1.2 + charge * 2.6 + Math.sin(mixer.time * 5) * 0.1);
      halo.material.color.copy(glow);
      halo.material.opacity = 0.12 + cast * 0.2 + charge * 0.35;
      orb.scale.setScalar(0.7 + cast * 0.4 + charge * 0.9);
    },
  };
}
