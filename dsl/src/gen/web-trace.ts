// Generated browser-only inspection code. Reading or drawing the overlay does not advance the game.
export const TRACE_BRIDGE = `
let highlightedEntityType = null;
function installEntityTrace(surface, hitTest) {
  let inspecting = false;
  const trace = Object.freeze({
    setInspectMode(enabled) { if (typeof enabled === 'boolean') inspecting = enabled; },
    highlight(entityType) {
      if (entityType === null || typeof entityType === 'string') highlightedEntityType = entityType;
    },
    // Coordinates are CSS pixels in the game viewport, independent of the canvas backing resolution.
    pickAt(x, y) {
      if (!Number.isFinite(x) || !Number.isFinite(y) || x < 0 || y < 0 || x >= innerWidth || y >= innerHeight) return null;
      const entity = hitTest(x, y);
      return entity ? { entityType: entity.type, entityId: entity.id, x, y } : null;
    },
  });
  window.__rjTrace = trace;
  const parent = window.parent;
  if (!parent || parent === window) return;
  surface.addEventListener('click', event => {
    if (!inspecting || event.button !== 0) return;
    const rect = surface.getBoundingClientRect();
    const hit = trace.pickAt((event.clientX - rect.left) * innerWidth / rect.width,
      (event.clientY - rect.top) * innerHeight / rect.height);
    if (hit) parent.postMessage({ type: 'ruojing:entity-picked', ...hit }, '*');
  }, { passive: true });
  window.addEventListener('message', event => {
    if (event.source !== parent || !event.data) return;
    const { type, enabled, entityType } = event.data;
    if (type === 'ruojing:set-inspect' && typeof enabled === 'boolean') {
      trace.setInspectMode(enabled);
      parent.postMessage({ type: 'ruojing:trace-ready' }, event.origin === 'null' ? '*' : event.origin);
    } else if (type === 'ruojing:highlight-entity' && (entityType === null || typeof entityType === 'string')) {
      trace.highlight(entityType);
    }
  });
}

function traceStroke(context) {
  context.lineWidth = 2;
  context.strokeStyle = '#46dcff';
  context.shadowColor = '#0b1824';
  context.shadowBlur = 4;
}
`;

export const TRACE_2D = `
function traceShape2d(entity) {
  if (!entity.alive || entity.dead || !entity.draw || MATS[entity.draw.mat]?.opacity === 0) return null;
  const { shape } = entity.draw, p = entity.draw.p ?? {};
  const circle = shape === 'sphere';
  const sprite = shape === 'sprite';
  if (sprite && (!entity._img?.complete || !entity._img.naturalWidth)) return null;
  const diameter = (p.radius ?? 0.5) * 2;
  const width = sprite ? (p.size ?? 1) : circle ? diameter : (p.width ?? diameter);
  const height = sprite ? (p.size ?? 1) : (p.height ?? diameter);
  return { x: ox + entity.pos.x * scale, y: oy - entity.pos.y * scale,
    w: Math.abs(width * entity.ws.x * scale), h: Math.abs(height * entity.ws.y * scale), angle: entity.we.z, circle };
}
function pickEntity2d(x, y) {
  // Canvas draws in array order; read back-to-front to pick the entity on top.
  for (let index = G.ents.length - 1; index >= 0; index--) {
    const entity = G.ents[index], shape = traceShape2d(entity);
    if (!shape || !shape.w || (!shape.circle && !shape.h)) continue;
    const dx = x - shape.x, dy = y - shape.y;
    if (shape.circle) {
      if (dx * dx + dy * dy <= (shape.w / 2) ** 2) return entity;
    } else {
      const sin = Math.sin(shape.angle), cos = Math.cos(shape.angle);
      if (Math.abs(dx * cos - dy * sin) <= shape.w / 2 && Math.abs(dx * sin + dy * cos) <= shape.h / 2) return entity;
    }
  }
  return null;
}
function drawTrace2d() {
  for (const entity of G.ents) {
    if (entity.type !== highlightedEntityType) continue;
    const shape = traceShape2d(entity);
    if (!shape) continue;
    ctx2d.save();
    traceStroke(ctx2d);
    ctx2d.translate(shape.x, shape.y);
    ctx2d.rotate(-shape.angle);
    if (shape.circle) {
      ctx2d.beginPath();
      ctx2d.arc(0, 0, shape.w / 2 + 3, 0, Math.PI * 2);
      ctx2d.stroke();
    } else ctx2d.strokeRect(-shape.w / 2 - 3, -shape.h / 2 - 3, shape.w + 6, shape.h + 6);
    ctx2d.restore();
  }
}
installEntityTrace(canvas, pickEntity2d);
`;

export const TRACE_3D = `
function pickEntity3d(x, y) {
  const roots = new Map(G.ents.filter(e => e.alive && !e.dead && e.obj?.visible).map(e => [e.obj, e]));
  const ray = new THREE.Raycaster(), clip = new THREE.Vector3();
  // Read the same camera and object transforms used to draw the preview.
  camera.updateMatrixWorld();
  scene.updateMatrixWorld();
  ray.layers.mask = camera.layers.mask;
  ray.setFromCamera({ x: x / innerWidth * 2 - 1, y: 1 - y / innerHeight * 2 }, camera);
  for (const hit of ray.intersectObjects([...roots.keys()], true)) {
    const materials = hit.object.material;
    const material = Array.isArray(materials) ? materials[hit.face?.materialIndex] : materials;
    if (material?.visible === false || material?.opacity === 0) continue;
    if (Math.abs(clip.copy(hit.point).project(camera).z) > 1) continue;
    for (let object = hit.object; object?.visible; object = object.parent) {
      if (roots.has(object)) return roots.get(object);
    }
  }
  return null;
}
let traceOverlay = null;
function drawTrace3d() {
  if (highlightedEntityType === null) {
    traceOverlay?.remove();
    traceOverlay = null;
    return;
  }
  if (!traceOverlay) {
    traceOverlay = document.createElement('canvas');
    traceOverlay.style.cssText = 'position:fixed;inset:0;pointer-events:none;';
    traceOverlay.setAttribute('aria-hidden', 'true');
    document.body.appendChild(traceOverlay);
  }
  const { width, height } = renderer.domElement;
  if (traceOverlay.width !== width) traceOverlay.width = width;
  if (traceOverlay.height !== height) traceOverlay.height = height;
  const context = traceOverlay.getContext('2d');
  const ratio = width / innerWidth;
  context.setTransform(ratio, 0, 0, height / innerHeight, 0, 0);
  context.clearRect(0, 0, innerWidth, innerHeight);
  traceStroke(context);
  const box = new THREE.Box3(), point = new THREE.Vector3();
  for (const entity of G.ents) {
    if (entity.type !== highlightedEntityType || !entity.alive || entity.dead || !entity.obj?.visible) continue;
    box.setFromObject(entity.obj);
    if (box.isEmpty()) continue;
    let left = Infinity, top = Infinity, right = -Infinity, bottom = -Infinity;
    for (const x of [box.min.x, box.max.x]) for (const y of [box.min.y, box.max.y]) for (const z of [box.min.z, box.max.z]) {
      point.set(x, y, z).project(camera);
      if (Math.abs(point.z) > 1) continue;
      const sx = (1 + point.x) * innerWidth / 2, sy = (1 - point.y) * innerHeight / 2;
      left = Math.min(left, sx); right = Math.max(right, sx);
      top = Math.min(top, sy); bottom = Math.max(bottom, sy);
    }
    if (right >= 0 && bottom >= 0 && left < innerWidth && top < innerHeight) {
      context.strokeRect(left - 3, top - 3, right - left + 6, bottom - top + 6);
    }
  }
}
installEntityTrace(renderer.domElement, pickEntity3d);
`;
