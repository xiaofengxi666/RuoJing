// 开放探索：风灵晶、宝箱（部分被石灯封印）、传送锚点与区域。
// 只管世界物件与判定，返回事件交给 main.js 播声音、加经验、弹提示。
import * as THREE from 'three';
import { createWindTrail } from './wind-trail.js';

const TAU = Math.PI * 2;
// [x, z, 高处]：高处的风灵晶需要跳起来才能碰到。
const CRYSTALS = [[9.5, 9.8, 0], [-4.6, -8.8, 0], [14.8, -12.5, 1], [-17.5, -6.5, 0], [19, 4, 0], [-11, 16.5, 1],
  [6, 22, 0], [30, -18, 0], [-31, -12, 1], [21, 27, 0], [-28, 22, 0], [2, -30, 1]];
// [x, z, 封印石灯序号或 -1]：封印宝箱放在对应石灯旁，坐标为相对石灯的偏移。
const CHESTS = [[16, 14, -1, 'wind'], [-20, -15, -1], [2.6, 2.4, 3], [-2.4, 2.8, 4], [2.8, 1.6, 5]];
const ANCHORS = [['营地锚点', -1.8, 13.2], ['东坡锚点', 28, 17], ['北岭锚点', -21, -25]];
export const REWARD = { crystal: 60, chest: 120, windChest: 200, anchor: 40, lantern: 50 };

export function regionAt(x, z) {
  if (Math.hypot(x, z + 1) < 18) return '风车营地';
  if (x > Math.abs(z)) return '东坡松林';
  if (-x > Math.abs(z)) return '西溪花甸';
  return z < 0 ? '北岭石阶' : '南风原野';
}

export function createExplore({ scene, camp, meadow, lanterns, fx }) {
  const clearOf = (x, z, gap) => !meadow.obstacles.some(o => Math.hypot(o.x - x, o.z - z) < o.radius + gap);
  const place = (x, z, gap = 1.5) => {
    for (let tries = 0; tries < 16 && !clearOf(x, z, gap); tries++) { x += 1.3; z -= 0.9; }
    return [x, z];
  };

  // ---- 风灵晶 ----
  const crystalGeometry = new THREE.OctahedronGeometry(0.3);
  const haloGeometry = new THREE.TorusGeometry(0.5, 0.025, 6, 32);
  const crystalMaterial = new THREE.MeshStandardMaterial({ color: '#c9f6ff', emissive: '#58d8ff', emissiveIntensity: 2.4, roughness: 0.2, metalness: 0.1 });
  const haloMaterial = new THREE.MeshBasicMaterial({ color: '#9fefff', transparent: true, opacity: 0.55, blending: THREE.AdditiveBlending, depthWrite: false, fog: false });
  const crystals = CRYSTALS.map(([cx, cz, high], index) => {
    const [x, z] = place(cx, cz, 0.9);
    const base = camp.heightAt(x, z) + (high ? 2.9 : 1.25);
    const group = new THREE.Group();
    const gem = new THREE.Mesh(crystalGeometry, crystalMaterial);
    gem.scale.set(0.8, 1.35, 0.8);
    const halo = new THREE.Mesh(haloGeometry, haloMaterial);
    halo.rotation.x = Math.PI / 2;
    group.add(gem, halo);
    group.position.set(x, base, z);
    scene.add(group);
    return { index, x, z, base, high: !!high, group, gem, halo, taken: false };
  });

  // ---- 宝箱 ----
  const wood = new THREE.MeshStandardMaterial({ color: '#8a5a32', roughness: 0.82 });
  const trim = new THREE.MeshStandardMaterial({ color: '#d9b25c', metalness: 0.6, roughness: 0.35 });
  const barrierMaterial = new THREE.MeshBasicMaterial({ color: '#7fb4ff', transparent: true, opacity: 0.2, blending: THREE.AdditiveBlending,
    depthWrite: false, side: THREE.DoubleSide, fog: false });
  const runeMaterial = new THREE.MeshBasicMaterial({ color: '#a9cbff', transparent: true, opacity: 0.8, blending: THREE.AdditiveBlending, depthWrite: false, fog: false });
  const chests = CHESTS.map(([cx, cz, seal, quest], index) => {
    const anchor = seal >= 0 ? lanterns[seal] : null;
    const [x, z] = place(anchor ? anchor.x + cx : cx, anchor ? anchor.z + cz : cz, 1.4);
    const group = new THREE.Group();
    const body = new THREE.Mesh(new THREE.BoxGeometry(1.1, 0.55, 0.72), wood);
    body.position.y = 0.28;
    const band = new THREE.Mesh(new THREE.BoxGeometry(1.14, 0.08, 0.76), trim);
    band.position.y = 0.5;
    const lid = new THREE.Group();
    lid.position.set(0, 0.55, -0.36);
    const cap = new THREE.Mesh(new THREE.CylinderGeometry(0.36, 0.36, 1.1, 14, 1, false, 0, Math.PI), wood);
    cap.rotation.z = Math.PI / 2; cap.rotation.y = Math.PI / 2; cap.position.z = 0.36;
    const lock = new THREE.Mesh(new THREE.BoxGeometry(0.18, 0.22, 0.06), trim);
    lock.position.set(0, 0.02, 0.73);
    lid.add(cap, lock);
    for (const part of [body, band, cap, lock]) { part.castShadow = true; part.receiveShadow = true; }
    group.add(body, band, lid);
    let barrier = null, rune = null;
    if (anchor || quest) {
      barrier = new THREE.Mesh(new THREE.SphereGeometry(1.05, 24, 14), quest ? barrierMaterial.clone() : barrierMaterial);
      barrier.position.y = 0.5;
      rune = new THREE.Mesh(new THREE.RingGeometry(0.9, 1.05, 6).rotateX(-Math.PI / 2), quest ? runeMaterial.clone() : runeMaterial);
      rune.position.y = 0.04;
      group.add(barrier, rune);
    }
    group.position.set(x, camp.heightAt(x, z), z);
    group.rotation.y = Math.atan2(-x, -z) + Math.PI;
    scene.add(group);
    meadow.obstacles.push({ x, z, radius: 0.7 });
    return { index, x, z, group, lid, barrier, rune, seal, quest, sealed: !!anchor, opened: false, open: 0,
      top: new THREE.Vector3(x, group.position.y + 0.8, z) };
  });

  // ---- 传送锚点 ----
  const stone = new THREE.MeshStandardMaterial({ color: '#8b918c', roughness: 0.92, flatShading: true });
  const beamGeometry = new THREE.ConeGeometry(0.3, 6, 16, 1, true).translate(0, 3, 0);
  const anchors = ANCHORS.map(([name, ax, az], index) => {
    const [x, z] = place(ax, az, 1.8);
    const group = new THREE.Group();
    const plinth = new THREE.Mesh(new THREE.CylinderGeometry(0.95, 1.1, 0.35, 8), stone);
    plinth.position.y = 0.17;
    const pillar = new THREE.Mesh(new THREE.CylinderGeometry(0.22, 0.32, 1.9, 6), stone);
    pillar.position.y = 1.3;
    for (const part of [plinth, pillar]) { part.castShadow = true; part.receiveShadow = true; }
    const core = new THREE.Mesh(new THREE.OctahedronGeometry(0.42), new THREE.MeshStandardMaterial({ roughness: 0.25, metalness: 0.2 }));
    core.position.y = 2.75; core.scale.set(0.8, 1.3, 0.8);
    const ring = new THREE.Mesh(new THREE.TorusGeometry(0.72, 0.04, 6, 40), trim);
    ring.position.y = 2.75; ring.rotation.x = Math.PI / 2;
    const beam = new THREE.Mesh(beamGeometry, new THREE.MeshBasicMaterial({ color: '#7fd8ff', transparent: true, opacity: 0, blending: THREE.AdditiveBlending,
      depthWrite: false, side: THREE.DoubleSide, fog: false }));
    beam.position.y = 2.6;
    group.add(plinth, pillar, core, ring, beam);
    group.position.set(x, camp.heightAt(x, z), z);
    scene.add(group);
    meadow.obstacles.push({ x, z, radius: 1.0 });
    return { index, name, x, z, group, core, ring, beam, active: false, top: new THREE.Vector3(x, group.position.y + 2.75, z) };
  });
  const paintAnchor = anchor => {
    anchor.core.material.color.set(anchor.active ? '#bff0ff' : '#7f8f99');
    anchor.core.material.emissive.set(anchor.active ? '#3cc4ff' : '#1d3a4a').multiplyScalar(anchor.active ? 2 : 0.6);
    anchor.beam.material.opacity = anchor.active ? 0.22 : 0;
  };

  const windTrail = createWindTrail({ scene, camp, place, chest: chests.find(chest => chest.quest === 'wind'), fx });
  let time = 0;
  const api = {
    crystals, chests, anchors, windTrail,
    reset(mode) {
      windTrail.reset(mode === 'free');
      for (const crystal of crystals) { crystal.taken = false; crystal.group.visible = true; crystal.group.scale.setScalar(1); }
      for (const chest of chests) {
        chest.opened = false; chest.open = 0; chest.lid.rotation.x = 0;
        chest.sealed = chest.seal >= 0 || (mode === 'free' && chest.quest === 'wind');
        if (chest.barrier) chest.barrier.visible = chest.rune.visible = chest.sealed;
      }
      for (const anchor of anchors) { anchor.active = false; paintAnchor(anchor); }
    },
    // 最近的可交互物：未开的宝箱或未激活的锚点。
    nearest(position) {
      let best = null, bestDistance = 2.5;
      for (const item of [...chests.filter(chest => !chest.opened), ...anchors.filter(anchor => !anchor.active)]) {
        const distance = Math.hypot(item.x - position.x, item.z - position.z);
        if (distance < bestDistance) { best = item; bestDistance = distance; }
      }
      if (!best) return null;
      if (best.lid) {
        const lockedLabel = best.quest === 'wind' ? '封印中 · 完成风铃花径' : '封印中 · 点亮旁边的石灯';
        return { item: best, kind: 'chest', usable: !best.sealed, label: best.sealed ? lockedLabel : '打开宝箱' };
      }
      return { item: best, kind: 'anchor', usable: true, label: `激活${best.name}` };
    },
    interact({ item, kind }) {
      if (kind === 'chest') {
        if (item.opened || item.sealed) return null;
        item.opened = true;
        fx.emit({ position: item.top, count: 60, speed: [1.5, 5], up: 4, color: '#fff1b0', colorEnd: '#ffb43c', size: [0.08, 0.2], sizeEnd: 0.02, life: [0.6, 1.4], gravity: 4, drag: 0.7 });
        fx.flash(item.top, '#ffd57a', 120, 0.6);
        if (item.quest === 'wind' && windTrail.claim()) return { type: 'windChest', xp: REWARD.windChest };
        return { type: 'chest', xp: REWARD.chest };
      }
      item.active = true;
      paintAnchor(item);
      fx.emit({ position: item.top, count: 45, speed: [1, 4], up: 2, color: '#d6f6ff', colorEnd: '#4fc3ff', size: [0.07, 0.16], sizeEnd: 0.02, life: [0.6, 1.3], gravity: 1, drag: 0.8 });
      fx.flash(item.top, '#7fd8ff', 120, 0.6);
      return { type: 'anchor', xp: REWARD.anchor, name: item.name };
    },
    // 每帧：动画、拾取风灵晶、解除封印。返回本帧发生的事件。
    update(dt, player) {
      time += dt;
      const events = [];
      for (const crystal of crystals) {
        if (crystal.taken) {
          if (crystal.group.visible) {
            crystal.group.scale.multiplyScalar(Math.max(0, 1 - dt * 9));
            crystal.group.position.y += dt * 3;
            if (crystal.group.scale.x < 0.05) crystal.group.visible = false;
          }
          continue;
        }
        crystal.group.position.y = crystal.base + Math.sin(time * 2 + crystal.index) * 0.12;
        crystal.gem.rotation.y += dt * 1.8;
        crystal.halo.rotation.z += dt * 0.7;
        crystal.halo.scale.setScalar(1 + Math.sin(time * 3 + crystal.index) * 0.08);
        if (!player) continue;
        const flat = Math.hypot(crystal.x - player.x, crystal.z - player.z), rise = Math.abs(player.y + 0.9 - crystal.group.position.y);
        if (flat < 1.1 && rise < 1.15) {
          crystal.taken = true;
          fx.emit({ position: crystal.group.position, count: 36, speed: [1, 4], up: 1.5, color: '#e6fbff', colorEnd: '#4fd4ff', size: [0.06, 0.15], sizeEnd: 0.02, life: [0.4, 1], gravity: -1, drag: 1 });
          events.push({ type: 'crystal', xp: REWARD.crystal, index: crystal.index });
        }
      }
      for (const chest of chests) {
        if (chest.sealed && lanterns[chest.seal]?.lit) {
          chest.sealed = false;
          chest.barrier.visible = chest.rune.visible = false;
          fx.emit({ position: chest.top, count: 50, speed: [2, 5], up: 1, color: '#d4e4ff', colorEnd: '#6f9dff', size: [0.06, 0.16], sizeEnd: 0.02, life: [0.5, 1.1], gravity: 0, drag: 1 });
          events.push({ type: 'unseal' });
        }
        if (chest.sealed) {
          chest.rune.rotation.y += dt * 0.8;
          chest.barrier.material.opacity = 0.16 + Math.sin(time * 2.4) * 0.05;
        }
        if (chest.opened && chest.open < 1) {
          chest.open = Math.min(1, chest.open + dt * 2.2);
          chest.lid.rotation.x = -1.9 * (1 - (1 - chest.open) ** 3);
        }
      }
      for (const anchor of anchors) {
        anchor.core.rotation.y += dt * (anchor.active ? 1.6 : 0.4);
        anchor.core.position.y = 2.75 + Math.sin(time * 1.6 + anchor.index) * 0.08;
        anchor.ring.rotation.z -= dt * 0.5;
      }
      return events;
    },
    stats() {
      const count = list => list.length;
      const crystalsTaken = crystals.filter(c => c.taken).length, chestsOpened = chests.filter(c => c.opened).length;
      const anchorsActive = anchors.filter(a => a.active).length, lit = lanterns.filter(l => l.lit).length;
      const done = crystalsTaken + chestsOpened * 2 + anchorsActive * 2 + lit;
      const total = count(crystals) + count(chests) * 2 + count(anchors) * 2 + count(lanterns);
      return { crystals: [crystalsTaken, crystals.length], chests: [chestsOpened, chests.length], anchors: [anchorsActive, anchors.length],
        lanterns: [lit, lanterns.length], percent: Math.floor(done / total * 100) };
    },
  };
  api.reset();
  return api;
}
export { TAU };
