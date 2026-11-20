// Cooperative model-use observations for three.js. No game state is simulated.
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';

const records = new Set();
const isBelow = (object, ancestor) => {
  for (let current = object; current; current = current.parent) {
    if (current === ancestor) return true;
  }
  return false;
};

function observeModels() {
  return { schema: 1, models: [...records].slice(-128).map(record => {
    const attached = isBelow(record.root, record.scene);
    const rendered = attached && record.draws.some(draw =>
      draw.scene === record.scene && isBelow(draw.mesh, record.root));
    return { target: record.target, sha256: record.sha256, attached, rendered };
  }) };
}

window.__ruojingModelEvidence = observeModels;

/** Load actual bytes, attach the GLTF scene and observe real mesh draw callbacks.
 * A draw callback proves submission to this renderer, not visibility of pixels,
 * correct materials, animation playback, or gameplay collision.
 * Pass a configured GLTFLoader as the third argument when decoders are needed.
 */
export async function loadModel(url, scene, loader = new GLTFLoader()) {
  if (!scene?.isScene) throw new TypeError('loadModel requires a THREE.Scene');
  const resolved = new URL(url, document.baseURI);
  const embedded = resolved.protocol === 'data:' || resolved.protocol === 'blob:';
  const target = embedded ? new URLSearchParams(resolved.hash.slice(1)).get('rj-model') || ''
    : decodeURIComponent(resolved.pathname).replace(/^\//, '');
  const response = await fetch(resolved);
  if (!response.ok) throw new Error(`Model HTTP ${response.status}: ${target || 'embedded model'}`);
  const bytes = await response.arrayBuffer();
  const digest = await crypto.subtle.digest('SHA-256', bytes);
  const sha256 = [...new Uint8Array(digest)].map(byte => byte.toString(16).padStart(2, '0')).join('');
  const gltf = await loader.parseAsync(bytes, embedded ? '' : new URL('.', resolved).href);
  const record = { target, sha256, root: gltf.scene, scene, draws: [] };
  const seen = new WeakSet();
  record.root.traverse(mesh => {
    if (!mesh.isMesh) return;
    const previous = mesh.onAfterRender;
    mesh.onAfterRender = function(renderer, renderedScene, ...args) {
      if (renderedScene === scene && renderer.getRenderTarget() === null
          && renderer.domElement.isConnected && !seen.has(mesh)) {
        seen.add(mesh);
        record.draws.push({mesh, scene: renderedScene});
      }
      previous?.call(this, renderer, renderedScene, ...args);
    };
  });
  scene.add(record.root);
  records.add(record);
  // Explicit lifecycle cleanup for games that repeatedly create and destroy models.
  gltf.releaseDeliveryObservation = () => records.delete(record);
  return gltf;
}
