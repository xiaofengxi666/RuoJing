import { AnimationMixer, OrthographicCamera, Scene, WebGLRenderer } from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { loadModel } from './vendor/ruojing-models.js';
import { modelUrl, observe } from './model-url.js';

window.__ruojingReady = false;
const scene = new Scene();
const loaded = observe ? await loadModel(modelUrl, scene) : await new GLTFLoader().loadAsync(modelUrl);
if (!observe) scene.add(loaded.scene);
const marker = loaded.scene.getObjectByName('Marker');
const mixer = new AnimationMixer(loaded.scene);
mixer.clipAction(loaded.animations[0]).play();
const camera = new OrthographicCamera(-1, 1, 1, -1, 0.1, 5);
camera.position.z = 2;
const renderer = new WebGLRenderer({ canvas: document.querySelector('canvas') });
renderer.setSize(128, 128);
const center = new Uint8Array(4);
function draw() {
  renderer.render(scene, camera);
  const context = renderer.getContext();
  context.readPixels(64, 64, 1, 1, context.RGBA, context.UNSIGNED_BYTE, center);
}
document.querySelector('button').onclick = () => { mixer.setTime(0.5); draw(); };
draw();
window.__ruojingInspect = () => ({
  vertices: marker.geometry.attributes.position.count,
  textureWidth: marker.material.map.image.width,
  redPixel: center[0] > 200 && center[1] < 40 && center[2] < 40,
  position: marker.position.x,
  fileRequests: performance.getEntriesByType('resource').filter(entry => /^(https?|file):/.test(entry.name)).length,
});
window.__ruojingReady = true;
