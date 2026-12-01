import * as THREE from '../three/three.module.js';
import {trackMeshAsset} from '../ruojing-production.js';

export { THREE };

export function world({background, position, lookAt = [0, 0, 0], fog = [28, 85], sky = '#e5f8ff', ground = '#526778'}) {
  const renderer = new THREE.WebGLRenderer({antialias: true});
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.5));
  const canvas = renderer.domElement;
  const stage = document.querySelector('#stage');
  const scene = new THREE.Scene();
  scene.background = new THREE.Color(background);
  scene.fog = new THREE.Fog(background, ...fog);
  const camera = new THREE.PerspectiveCamera(44, 1, 0.1, 120);
  camera.position.set(...position);
  camera.lookAt(...lookAt);
  const sun = new THREE.DirectionalLight('#fff0d2', 2.7);
  sun.position.set(-5, 10, 4);
  scene.add(sun, new THREE.HemisphereLight(sky, ground, 2.1));
  let animate;
  function resize() {
    if (!canvas.isConnected) return;
    const width = stage.clientWidth;
    const height = stage.clientHeight;
    if (!width || !height) return;
    camera.aspect = width / height;
    camera.fov = 2 * Math.atan(Math.tan(22 * Math.PI / 180) * Math.max(1, 1.14 / camera.aspect)) * 180 / Math.PI;
    camera.updateProjectionMatrix();
    renderer.setSize(width, height, false);
  }
  const observer = new ResizeObserver(resize);
  observer.observe(stage);
  renderer.setAnimationLoop(now => {
    if (!canvas.isConnected) return;
    animate?.(now);
    renderer.render(scene, camera);
  });
  return {canvas, scene, camera, animate(callback) { animate = callback; }};
}

export function mesh(geometry, color, position = [0, 0, 0]) {
  const object = new THREE.Mesh(geometry, new THREE.MeshStandardMaterial({color, roughness: .82}));
  object.position.set(...position);
  return object;
}

export function box(w, h, d, color, x, y, z) {
  return mesh(new THREE.BoxGeometry(w, h, d), color, [x, y, z]);
}

export function groundMark(image, size, y) {
  const texture = new THREE.Texture(image);
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.needsUpdate = true;
  const material = new THREE.MeshBasicMaterial({map: texture, transparent: true, depthWrite: false});
  const mark = new THREE.Mesh(new THREE.PlaneGeometry(size, size), material);
  mark.rotation.x = -Math.PI / 2;
  mark.position.y = y;
  trackMeshAsset(mark, image.src);
  return mark;
}
