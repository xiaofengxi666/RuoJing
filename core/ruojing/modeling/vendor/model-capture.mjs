import * as THREE from 'three';
import { GLTFLoader } from './vendor/three/addons/loaders/GLTFLoader.js';
import { createMotionProbe } from './motion-metrics.mjs';

const vector = (values) => new THREE.Vector3(...values);
const round = (value, digits) => Number(value.toFixed(digits));
const looping = new Set(['idle', 'walk', 'run', 'fall']);
const views = { front: [0, 0, 1], back: [0, 0, -1], side: [1, 0, 0], left: [-1, 0, 0],
  top: [0, 1, 0], perspective: [.85, .75, 1.15] };
const spriteViews = { front: [0, 0, 1], side: [-1, 0, 0], three_quarter: [-1, .8, 1] };

function cameraInfo(camera) {
  return { type: camera.type, location: camera.position.toArray(), matrix_world: camera.matrixWorld.toArray(),
    projection_matrix: camera.projectionMatrix.toArray(), clip_start: camera.near, clip_end: camera.far };
}

function viewCapture(job, model, manifest) {
  const bounds = new THREE.Box3().setFromObject(model, true);
  const center = bounds.getCenter(new THREE.Vector3());
  const span = bounds.getSize(new THREE.Vector3()).length() * 1.1;
  if (!Number.isFinite(span) || span <= 0) throw Error('模型没有可取景的网格');
  const cameras = job.names.map(name => {
    const camera = name === 'perspective' ? new THREE.PerspectiveCamera(35, 1, span / 1000, span * 6)
      : new THREE.OrthographicCamera(-span / 2, span / 2, span / 2, -span / 2, span / 1000, span * 6);
    camera.position.copy(center).addScaledVector(vector(views[name]).normalize(), span * 2);
    if (name === 'top') camera.up.set(0, 0, -1);
    camera.lookAt(center);
    camera.updateMatrixWorld();
    return camera;
  });
  manifest.views = Object.fromEntries(job.names.map((name, index) => [name, {
    camera: cameraInfo(cameras[index]), resolution: [job.px, job.px], floor_visible: false }]));
  return { width: job.px, height: job.px, cameraAt: index => cameras[index], result: { render_manifest: manifest } };
}

async function spriteCapture(job, gltf, meshes, manifest) {
  const model = gltf.scene;
  const skeleton = meshes.find(mesh => mesh.isSkinnedMesh)?.skeleton;
  if (!skeleton?.bones.length) throw Error('模型没有蒙皮骨架');
  const boneSet = new Set(skeleton.bones);
  const root = skeleton.bones.find(bone => {
    for (let parent = bone.parent; parent; parent = parent.parent) if (boneSet.has(parent)) return false;
    return true;
  });
  const mixer = new THREE.AnimationMixer(model);
  const timeline = job.clips.map(name => {
    const matches = gltf.animations.filter(clip => clip.name === name);
    if (matches.length !== 1 || !matches[0].tracks.length) throw Error(`需要唯一且有效的动作：${name}`);
    const clip = matches[0];
    const count = Math.max(1, Math.round(clip.duration * job.fps));
    if (!(clip.duration > 0) || !Number.isFinite(count) || count > 512) throw Error('动作时长无效或帧数过多，请降低 fps');
    const times = Array.from({ length: count }, (_, index) => index / job.fps);
    if (!looping.has(name) && times.at(-1) < clip.duration) times.push(clip.duration);
    const action = mixer.clipAction(clip).setLoop(THREE.LoopOnce, 1);
    action.clampWhenFinished = true;
    return { name, times, duration: clip.duration, action };
  });
  const sampleCount = timeline.reduce((total, item) => total + item.times.length, 0);
  const vertices = meshes.reduce((total, mesh) => total + mesh.geometry.attributes.position.count, 0);
  if (sampleCount > 512 || sampleCount * vertices > 40_000_000) throw Error('动作采样超出检查上限，请减少动作、帧率或网格顶点');
  const direction = vector(spriteViews[job.view]).normalize();
  const right = new THREE.Vector3().crossVectors(model.up, direction).normalize();
  const up = new THREE.Vector3().crossVectors(direction, right);
  const camera = new THREE.OrthographicCamera();
  const follow = new THREE.Vector3();
  let playing;
  function pose(item, seconds) {
    if (playing !== item.action) {
      mixer.stopAllAction();
      playing = item.action;
    }
    playing.reset().play();
    playing.time = seconds;
    mixer.update(0);
    model.updateMatrixWorld(true);
    root.getWorldPosition(follow);
    follow.y = 0;
  }
  const bounds = new THREE.Box3(), projected = new THREE.Vector3();
  let floor = Infinity;
  const probe = createMotionProbe(meshes, sampleCount);
  const samples = [], clips = [], motion_checks = [];
  function expandBounds(vertex) {
    vertex.sub(follow);
    floor = Math.min(floor, vertex.y);
    bounds.expandByPoint(projected.set(vertex.dot(right), vertex.dot(up), vertex.dot(direction)));
  }
  for (const [row, item] of timeline.entries()) {
    pose(item, 0);
    const start = follow.clone();
    pose(item, item.duration);
    const advance = follow.clone().sub(start).dot(right);
    clips.push({ name: item.name, row, frames: item.times.length, duration: round(item.duration, 3),
      loop: looping.has(item.name), advance_px: advance });
    for (const [column, seconds] of item.times.entries()) {
      if (!(samples.length % 8)) await new Promise(resolve => setTimeout(resolve, 0));
      pose(item, seconds);
      probe.sample(column, seconds, expandBounds);
      samples.push({ clip: item.name, row, column, time_seconds: seconds });
    }
    motion_checks.push({ row, ...probe.finishClip() });
  }
  const size = bounds.getSize(new THREE.Vector3()), center = bounds.getCenter(new THREE.Vector3());
  const pad = .04 * Math.max(size.x, size.y);
  const height = job.frame_height, ppm = height / (size.y + 2 * pad);
  const width = Math.max(8, 2 * Math.ceil((size.x + 2 * pad) * ppm / 2));
  const columns = Math.max(...clips.map(clip => clip.frames));
  if (!Number.isFinite(ppm) || !Number.isFinite(width) || width > 1024 || width * columns > 8192 ||
      width * columns * height * clips.length > 16_777_216) throw Error('精灵图过大或没有可渲染的网格，请降低高度或 fps');
  const distance = size.length() * 2 + 1;
  camera.left = -width / (2 * ppm); camera.right = -camera.left;
  camera.top = height / (2 * ppm); camera.bottom = -camera.top;
  camera.near = .001; camera.far = distance * 3;
  camera.up.copy(up);
  camera.updateProjectionMatrix();
  const target = right.clone().multiplyScalar(center.x).addScaledVector(up, center.y).addScaledVector(direction, center.z);
  const cameraAt = index => {
    const sample = samples[index];
    pose(timeline[sample.row], sample.time_seconds);
    camera.position.copy(target).add(follow).addScaledVector(direction, distance);
    camera.lookAt(target.clone().add(follow));
    camera.updateMatrixWorld();
    return camera;
  };
  for (const clip of clips) clip.advance_px = round(clip.advance_px * ppm, 1);
  Object.assign(manifest, { view: job.view, style: job.style, sample_fps: job.fps, resolution: [width, height],
    camera: cameraInfo(cameraAt(0)), frames: samples, motion_checks });
  return { width, height, cameraAt, result: { frame_width: width, frame_height: height, columns,
    anchor: [round(width / 2 - center.x * ppm, 2), round(height / 2 - (floor * up.y - center.y) * ppm, 2)],
    pixels_per_meter: round(ppm, 3), clips, render_manifest: manifest } };
}

async function prepare() {
  const job = await (await fetch('./job.json')).json();
  const manager = new THREE.LoadingManager();
  const resourceErrors = [];
  manager.onError = url => resourceErrors.push(url.slice(0, 100));
  manager.setURLModifier(url => {
    if (url === './model.glb' || url.startsWith(`blob:${location.origin}/`) || url.startsWith('data:')) return url;
    throw Error('仅支持资源内嵌的 GLB');
  });
  const gltf = await new GLTFLoader(manager).loadAsync('./model.glb');
  if (resourceErrors.length) throw Error('未能加载内嵌资源');
  const scene = new THREE.Scene(), meshes = [];
  scene.add(gltf.scene);
  gltf.scene.traverse(object => {
    if (object.isLight) object.visible = false;
    if (object.isMesh && object.geometry.attributes.position) {
      if (object.isInstancedMesh) throw Error('实例化网格尚不支持精确取景，请先展开实例');
      object.frustumCulled = false;
      meshes.push(object);
    }
  });
  if (!meshes.length) throw Error('当前场景没有可渲染的网格');
  scene.updateMatrixWorld(true);
  const light = new THREE.DirectionalLight(0xffffff, 2);
  light.position.set(3, 5, 4);
  scene.add(new THREE.HemisphereLight(0xffffff, 0x8894aa, 1.6), light);
  const renderer = new THREE.WebGLRenderer({ alpha: true, antialias: job.style !== 'pixel', preserveDrawingBuffer: true });
  renderer.setClearColor(0, 0);
  const manifest = { renderer: 'three.js', three_revision: THREE.REVISION, color_space: renderer.outputColorSpace,
    lighting: { hemisphere: [0xffffff, 0x8894aa, 1.6], key: { color: 0xffffff, intensity: 2, position: [3, 5, 4] } } };
  const capture = job.operation === 'views' ? viewCapture(job, gltf.scene, manifest) : await spriteCapture(job, gltf, meshes, manifest);
  renderer.setSize(capture.width, capture.height, false);
  globalThis.captureFrame = index => {
    const camera = capture.cameraAt(index);
    renderer.render(scene, camera);
    if (renderer.getContext().isContextLost()) throw Error('WebGL 上下文已丢失');
    return { png: renderer.domElement.toDataURL('image/png'), camera_location: camera.position.toArray() };
  };
  globalThis.captureState = { result: capture.result };
}

prepare().catch(error => { globalThis.captureState = { error: String(error) }; });
