import * as THREE from 'three';

const COURSE = [
  { x: 2.3, z: 12.5 }, { x: 6.8, z: 21.5 }, { x: 17.8, z: 24, high: true }, { x: 22.3, z: 16.4 },
];
const EMBER_SECONDS = 8;
const RECORD_KEY = 'ruojing.windsong-meadow.wind-rings.v1';

function readBest() {
  try {
    const value = Number(localStorage.getItem(RECORD_KEY));
    return Number.isFinite(value) && value > 0 ? value : null;
  } catch { return null; }
}

function makeBellflower() {
  const flower = new THREE.Group();
  const green = new THREE.MeshStandardMaterial({ color: '#498c68', roughness: 0.7 });
  const ivory = new THREE.MeshStandardMaterial({ color: '#ecffdf', emissive: '#76cfaf', emissiveIntensity: 0.46, roughness: 0.48 });
  const oval = new THREE.SphereGeometry(1, 10, 8);
  const stem = new THREE.Mesh(new THREE.CylinderGeometry(0.06, 0.11, 1.5, 8), green);
  stem.position.y = 0.75;
  flower.add(stem);
  const petals = [];
  for (let i = 0; i < 6; i++) {
    const whorl = new THREE.Group();
    whorl.position.y = 1.36;
    whorl.rotation.y = i * Math.PI / 3;
    const hinge = new THREE.Group();
    const petal = new THREE.Mesh(oval, ivory);
    petal.scale.set(0.28, 0.56, 0.14);
    petal.position.set(0, 0.41, 0.16);
    hinge.add(petal);
    const leaf = new THREE.Mesh(oval, green);
    leaf.scale.set(0.16, 0.1, 0.55);
    leaf.position.set(0, -0.93 + (i % 2) * 0.2, 0.34);
    leaf.rotation.x = -0.38;
    whorl.add(hinge, leaf);
    flower.add(whorl);
    petals.push(hinge);
  }
  const seed = new THREE.Mesh(new THREE.IcosahedronGeometry(0.24, 1),
    new THREE.MeshStandardMaterial({ color: '#fff2ae', emissive: '#ffcb59', emissiveIntensity: 1.45 }));
  seed.position.y = 1.72;
  return { flower, seed, petals };
}

export function createWindTrail({ scene, camp, place, chest, fx }) {
  const root = new THREE.Group();
  const { flower, seed, petals } = makeBellflower();
  const [x, z] = place(2.3, 7.5);
  flower.position.set(x, camp.heightAt(x, z), z);
  root.add(flower, seed);
  const seedGoal = new THREE.Vector3();
  const hoop = new THREE.TorusGeometry(1.32, 0.075, 8, 48);
  const spark = new THREE.OctahedronGeometry(0.16);
  const lit = new THREE.MeshBasicMaterial({ color: new THREE.Color('#baffdb').multiplyScalar(1.65) });
  const faint = new THREE.MeshBasicMaterial({ color: '#a6dbc5', transparent: true, opacity: 0.28, depthWrite: false });
  let previous = flower.position;
  const rings = COURSE.map(point => {
    const [rx, rz] = place(point.x, point.z, 1.9);
    const mesh = new THREE.Mesh(hoop, faint);
    mesh.position.set(rx, camp.heightAt(rx, rz) + (point.high ? 2.65 : 1.25), rz);
    mesh.rotation.y = Math.atan2(rx - previous.x, rz - previous.z);
    previous = mesh.position;
    for (let i = 0; i < 3; i++) {
      const mote = new THREE.Mesh(spark, lit);
      const angle = i * Math.PI * 2 / 3;
      mote.position.set(1.32 * Math.cos(angle), 1.32 * Math.sin(angle), 0);
      mesh.add(mote);
    }
    root.add(mesh);
    return mesh;
  });
  scene.add(root);

  let stage = 'off', passed = 0, startedAt = null, emberLeft = 0;
  let lastTime = null, best = readBest();
  const running = () => stage === 'rings' || stage === 'race';
  function setStage(next) {
    stage = next;
    root.visible = stage !== 'off';
    chest.barrier.material.color.set(stage === 'charged' ? '#ff923c' : '#8ec5d2');
    chest.rune.material.color.set(stage === 'charged' ? '#ffd589' : '#c4e8ff');
    for (const [i, ring] of rings.entries()) {
      ring.visible = running() && i >= passed;
      ring.material = i === passed ? lit : faint;
      for (const mote of ring.children) mote.visible = i === passed;
    }
  }
  function target() {
    if (running()) return rings[passed].position;
    if (stage === 'off') return null;
    if (['bud', 'bloom', 'done'].includes(stage)) return flower.position;
    return chest.top;
  }
  function hint(now) {
    switch (stage) {
      case 'bud': return '用「生长」催开金星处的花苞';
      case 'bloom': return '用「疾风」吹送花种';
      case 'rings': case 'race': {
        const command = COURSE[passed].high ? '跳穿高环' : '穿过风环';
        return command + ' ' + (passed + 1) + '/' + rings.length + (startedAt === null ? ' · 入环起计' : ' · ' + Math.floor(now - startedAt) + ' 秒');
      }
      case 'ember': return '用火球点燃宝箱封印';
      case 'charged': return '用落雷击中余焰 · ' + Math.ceil(emberLeft) + ' 秒';
      case 'treasure': return '靠近宝箱，领取「踏风」';
      case 'done': return '疾风吹花可再赛 · 最快 ' + best.toFixed(1) + ' 秒';
      default: return '';
    }
  }
  function note(text, tone) { return { text, tone }; }
  function hit(spell, point, radius) {
    const goal = target();
    if (!goal || running() || Math.hypot(point.x - goal.x, point.z - goal.z) > radius) return;
    if (stage === 'bud' && spell === 'grow') {
      setStage('bloom');
      return note('风铃花开了，试着用疾风吹动花种', 1);
    }
    if ((stage === 'bloom' || stage === 'done') && spell === 'gust') {
      passed = 0; startedAt = null;
      setStage(stage === 'done' ? 'race' : 'rings');
      return note('循着花种穿过风环，第一环开始计时', 2);
    }
    if ((stage === 'ember' || stage === 'charged') && spell === 'fire') {
      emberLeft = EMBER_SECONDS;
      setStage('charged');
      return note('封印燃起余焰，快引下落雷', 2);
    }
    if (stage === 'charged' && spell === 'bolt') {
      setStage('treasure');
      chest.sealed = chest.barrier.visible = chest.rune.visible = false;
      fx.flash(chest.top, '#ffe59b', 135, 0.65);
      return note('火雷共鸣，宝箱的封印解除了', 5);
    }
  }
  function update(dt, player, now) {
    if (stage === 'off') return;
    const spread = stage === 'bud' ? 0.12 : 1.22;
    for (const petal of petals) petal.rotation.x = THREE.MathUtils.damp(petal.rotation.x, spread, 6, dt);
    const destination = target();
    seedGoal.copy(destination);
    seedGoal.y += (destination === flower.position ? 1.78 : destination === chest.top ? 0.82 : 0) + Math.sin(now * 2.6) * 0.12;
    seed.position.lerp(seedGoal, 1 - Math.exp(-dt * 3.4));
    seed.rotation.y += dt * 1.6;
    if (stage === 'charged') {
      // 余焰与法术冷却使用相同的步长；追逐风环的纪录则按实际游玩时间计算。
      emberLeft = Math.max(0, emberLeft - dt);
      if (emberLeft === 0) {
        setStage('ember');
        return note('余焰熄了，可以再用火球点燃', 0);
      }
    }
    if (!running()) return;
    const ring = rings[passed];
    ring.rotateZ(dt * 0.9);
    if (Math.hypot(player.x - ring.position.x, player.z - ring.position.z) > 1.45 ||
        Math.abs(player.y + 1.0 - ring.position.y) > 0.98) return;
    fx.emit({ position: ring.position, color: '#fff0ac', colorEnd: '#8debc3', count: 28, speed: [1, 4],
      size: [0.08, 0.17], sizeEnd: 0.02, up: 1.2, life: [0.4, 1.0], style: 'leaf' });
    startedAt ??= now;
    passed++;
    if (passed < rings.length) {
      setStage(stage);
      return note('风环 ' + passed + ' / ' + rings.length, passed);
    }
    lastTime = Math.max(0.1, Math.round((now - startedAt) * 10) / 10);
    if (best === null || lastTime < best) {
      best = lastTime;
      try { localStorage.setItem(RECORD_KEY, String(best)); } catch { /* 本次游玩仍保留纪录 */ }
    }
    setStage(stage === 'race' ? 'done' : 'ember');
    return note('风环用时 ' + lastTime.toFixed(1) + ' 秒 · 最快 ' + best.toFixed(1) + ' 秒', 5);
  }
  return {
    hit, update, target, hint,
    get windstep() { return stage !== 'off' && chest.opened; },
    reset(enabled) {
      passed = 0; startedAt = null; emberLeft = 0; lastTime = null;
      seed.position.copy(flower.position);
      seed.position.y += 1.78;
      for (const petal of petals) petal.rotation.x = 0.12;
      setStage(enabled ? 'bud' : 'off');
    },
    claim() {
      if (stage !== 'treasure') return false;
      setStage('done');
      return true;
    },
    snapshot() {
      const point = target();
      return { stage, passed, total: rings.length, lastTime, best, windstep: this.windstep,
        target: point ? { x: point.x, y: point.y, z: point.z } : null };
    },
  };
}
