import * as THREE from 'three';
import { CAMP } from './camp.js';
import { SITES } from './story.js';

const SEEDS = [-5.9, 7.0];
const REED_BELL = [-10.0, 6.9];
const RODS = [[-0.6, -9.8], [6.4, -11.0]];
const WHEEL = [5.8, -1.3];
const FAR_BANK = [-15.22, 6.25];

export function createStoryWorld({ scene, camp, fx, keeper }) {
  const root = new THREE.Group();
  root.visible = false;
  scene.add(root);
  const paint = (color, options) => new THREE.MeshStandardMaterial({ color, roughness: 0.82, ...options });
  const wood = paint('#74523c'), brass = paint('#c28c48', { metalness: 0.48 });
  const stone = paint('#7c897d'), cloth = paint('#ece3ae', { side: THREE.DoubleSide });
  const teal = paint('#68b69c', { side: THREE.DoubleSide });
  const foliage = paint('#83ad48');
  const paper = paint('#fff0ca'), seal = paint('#a64234');
  const live = color => paint(color, { emissive: color, emissiveIntensity: 0.2 });
  const glow = {
    vane: live(SITES.vane.color), reeds: live(SITES.reeds.color), relay: live(SITES.relay.color), mail: live('#ffcf80'), bank: live('#ffbd61'),
  };
  const prop = (x, z) => {
    const group = new THREE.Group();
    group.position.set(x, camp.heightAt(x, z), z);
    root.add(group);
    return group;
  };
  function mesh(parent, geometry, material, x, y, z) {
    const object = new THREE.Mesh(geometry, material);
    object.position.set(x, y, z);
    object.castShadow = true;
    object.receiveShadow = true;
    parent.add(object);
    return object;
  }
  const box = (parent, material, w, h, d, x, y, z) => mesh(parent, new THREE.BoxGeometry(w, h, d), material, x, y, z);
  const pole = (parent, material, r, h, x, y, z) => mesh(parent, new THREE.CylinderGeometry(r, r * 1.12, h, 10), material, x, y, z);
  const crystal = new THREE.OctahedronGeometry(1);
  function beacon(parent, material, x, y, z, scale) {
    const object = mesh(parent, crystal, material, x, y, z);
    object.scale.set(scale, scale * 1.56, scale);
    return object;
  }
  function ribbon(parent, material, length, width) {
    const geometry = new THREE.PlaneGeometry(length, width, 12, 1);
    return mesh(parent, geometry, material, length * 0.47, 0, 0);
  }
  function ripple(ribbonMesh, time) {
    const position = ribbonMesh.geometry.attributes.position;
    for (let i = 0; i < position.count; i++) {
      const x = position.getX(i) + ribbonMesh.position.x;
      position.setZ(i, Math.sin(time * 3 - x * 4) * Math.max(0, x) * 0.21);
    }
    position.needsUpdate = true;
  }
  const distance = (p, coordinates) => Math.hypot(p.x - coordinates[0], p.z - coordinates[1]);

  const vane = prop(SITES.vane.x, SITES.vane.z);
  vane.rotation.y = 0.2;
  box(vane, stone, 1.15, 0.28, 1.15, 0, 0.14, 0);
  pole(vane, wood, 0.12, 2.5, 0, 1.31, 0);
  const wheel = new THREE.Group();
  wheel.position.set(0, 2.25, 0.28);
  vane.add(wheel);
  mesh(wheel, new THREE.TorusGeometry(0.95, 0.05, 8, 32), brass, 0, 0, 0);
  beacon(wheel, glow.vane, 0, 0, 0.15, 0.19);
  for (let i = 0; i < 4; i++) {
    const blade = new THREE.Group();
    blade.rotation.z = i * Math.PI / 2 + 0.32;
    wheel.add(blade);
    box(blade, wood, 0.08, 0.88, 0.08, 0, 0.47, 0);
    const sail = mesh(blade, new THREE.PlaneGeometry(0.35, 0.62), i % 2 ? teal : cloth, 0.15, 0.58, 0.03);
    sail.rotation.y = 0.34;
  }
  const banners = [];
  for (const [x, z, rotation] of [[-2.4, 6.9, 1.1], [-3.8, 8.1, 0.8], [-6.6, 9.4, 0.2]]) {
    const post = prop(x, z);
    post.rotation.y = rotation;
    pole(post, wood, 0.075, 1.7, 0, 0.85, 0);
    const strip = ribbon(post, cloth, 1.15, 0.21);
    strip.position.y = 1.56;
    banners.push(strip);
  }

  const seedBed = prop(...SEEDS);
  const seedMound = mesh(seedBed, new THREE.CylinderGeometry(0.69, 0.92, 0.27, 11), wood, 0, 0.03, 0);
  seedMound.rotation.z = -0.08;
  for (const [x, z] of [[-0.41, 0.17], [0.24, 0.09], [0.04, -0.3]]) {
    const stalk = pole(seedBed, foliage, 0.045, 0.52, x, 0.34, z);
    stalk.rotation.z = x * 0.58;
    beacon(seedBed, glow.reeds, x * 0.86, 0.7, z, 0.2);
  }
  const leaves = [];
  for (const [x, z, scale] of [[-6.85, 6.78, 1], [-8.0, 6.46, 1.12], [-9.15, 6.82, 1.24], [-10.2, 7.02, 1.12]]) {
    const group = prop(x, z);
    group.position.y = Math.max(group.position.y + 0.16, camp.aimHeightAt(x, z) + 0.1);
    const leaf = mesh(group, new THREE.CylinderGeometry(scale, scale * 0.94, 0.13, 16, 1, false, 0.22, Math.PI * 1.87), foliage, 0, 0, 0);
    leaf.scale.z = 0.68;
    for (const turn of [-0.65, 0, 0.65]) {
      const vein = box(group, glow.reeds, 0.67 * scale, 0.016, 0.022, 0.22, 0.074, Math.sin(turn) * 0.12);
      vein.rotation.y = turn;
    }
    leaves.push(group);
  }
  const bellStand = prop(...REED_BELL);
  bellStand.position.y = leaves.at(-1).position.y + 0.03;
  pole(bellStand, wood, 0.095, 1.3, -0.39, 0.65, 0);
  box(bellStand, wood, 0.83, 0.07, 0.12, -0.05, 1.27, 0);
  const bell = mesh(bellStand, new THREE.CylinderGeometry(0.15, 0.34, 0.45, 14, 1, true), brass, 0.22, 1.02, 0);
  bell.material.side = THREE.DoubleSide;
  const tongue = beacon(bellStand, glow.reeds, 0.22, 0.76, 0, 0.13);

  const rodLamps = RODS.map(([x, z], i) => {
    const rod = prop(x, z);
    box(rod, stone, 1.0, 0.38, 1.0, 0, 0.19, 0);
    pole(rod, brass, 0.09, 2.5, 0, 1.47, 0);
    for (const y of [0.65, 1.15, 1.65, 2.3]) {
      mesh(rod, new THREE.TorusGeometry(0.22, 0.05, 6, 16).rotateX(Math.PI / 2), stone, 0, y, 0);
    }
    const lamp = beacon(rod, glow.relay.clone(), 0, 2.71, 0, 0.24);
    lamp.rotation.y = i * 1.4;
    return lamp;
  });
  const junction = prop(3.16, -8.4);
  box(junction, stone, 1.18, 0.64, 0.84, 0, 0.32, 0);
  beacon(junction, glow.relay, 0, 0.83, 0, 0.22);
  function wire(points, material) {
    const path = new THREE.CatmullRomCurve3(points.map(([x, z]) => new THREE.Vector3(x, camp.heightAt(x, z) + 0.16, z)));
    mesh(root, new THREE.TubeGeometry(path, 32, 0.06, 5, false), material, 0, 0, 0);
  }
  const wires = rodLamps.map(lamp => lamp.material);
  wire([RODS[0], [0.2, -9.4], [1.9, -9.0], [3.16, -8.4]], wires[0]);
  wire([RODS[1], [5.7, -10.5], [4.4, -9.3], [3.16, -8.4]], wires[1]);
  wire([[3.16, -8.4], [3.77, -6.65], [4.2, -4], [4.57, -2.6], WHEEL], glow.relay);

  const mailbox = prop(...WHEEL);
  pole(mailbox, wood, 0.11, 1.3, 0, 0.65, 0);
  box(mailbox, wood, 0.87, 0.54, 0.59, 0, 1.36, 0);
  box(mailbox, brass, 0.91, 0.1, 0.66, 0, 1.66, 0);
  beacon(mailbox, glow.mail, 0.05, 1.37, 0.31, 0.13);
  const pocket = prop(11.55, 3.4);
  box(pocket, wood, 1.0, 0.47, 0.72, 0, 0.235, 0);
  const lid = new THREE.Group();
  lid.position.set(0, 0.49, -0.36);
  pocket.add(lid);
  box(lid, wood, 1.05, 0.12, 0.75, 0, 0, 0.36);
  const rosin = beacon(pocket, seal, 0, 0.47, 0.4, 0.18);
  const farLamp = prop(...FAR_BANK);
  box(farLamp, stone, 1.2, 0.32, 0.98, -0.12, 0.16, 0);
  pole(farLamp, wood, 0.08, 1.7, 0, 0.85, 0);
  beacon(farLamp, glow.bank, 0, 1.8, 0, 0.28);
  const secondLamp = beacon(farLamp, glow.bank, -0.82, 1.23, -0.2, 0.21);

  const letter = new THREE.Group();
  root.add(letter);
  box(letter, paper, 0.64, 0.41, 0.065, 0, 0, 0);
  beacon(letter, seal, 0, -0.02, 0.035, 0.079);
  const path = new THREE.CubicBezierCurve3(
    mailbox.position.clone().add(new THREE.Vector3(0, 1.65, 0)),
    new THREE.Vector3(3, 10.2, 3.1),
    new THREE.Vector3(-11.5, 8.5, 7),
    farLamp.position.clone().add(new THREE.Vector3(0, 1.82, 0)),
  );
  keeper.group.position.set(2.7, camp.heightAt(2.7, 1.2), 1.2);
  keeper.group.rotation.y = -0.38;
  root.add(keeper.group);

  const repairs = {};
  const rods = [false, false];
  let active = false, grown = false, resinMelted = false, found = false, sent = false, reply = false;
  let bloom = 0, flight = 0, spark = 0;
  let time = 0;
  const pulsePosition = new THREE.Vector3();
  const hint = text => ({ hint: text });
  function pulse(x, z, color, height = 1.2) {
    pulsePosition.set(x, camp.heightAt(x, z) + height, z);
    fx.flash(pulsePosition, color, 108, 0.68);
    fx.emit({ position: pulsePosition, count: 32, speed: [0.7, 2.5], up: 1.4, color, size: [0.065, 0.15],
      sizeEnd: 0.022, life: [0.6, 1.2], gravity: 1, drag: 0.6 });
  }
  function repair(key) {
    repairs[key] = true;
    const { x, z, color } = SITES[key];
    pulse(x, z, color, 2);
    return { repair: key, hint: SITES[key].done };
  }
  function ready() {
    return Object.keys(SITES).every(key => repairs[key]);
  }
  function onLeaf(leaf, x, z) {
    return leaf.visible && Math.hypot(x - leaf.position.x, (z - leaf.position.z) / 0.7) < 0.96;
  }
  const spellTargets = [
    { id: 'vane', spell: 'gust', name: SITES.vane.name, point: vane.position.clone().add(new THREE.Vector3(0, 2.18, 0)), range: 17, available: () => !repairs.vane },
    { id: 'seeds', spell: 'grow', name: '岸边种芽', point: seedBed.position.clone().add(new THREE.Vector3(0, 0.62, 0)), range: 15, available: () => !grown },
    ...RODS.map(([x, z], index) => ({
      id: 'rod-' + index, spell: 'bolt', name: '引雷柱', point: propPoint(x, z, 1.5), range: 18, available: () => !rods[index],
    })),
    { id: 'cache', spell: 'fire', name: '松脂木匣', point: pocket.position.clone().add(new THREE.Vector3(0, 0.48, 0)), range: 36, available: () => !resinMelted },
  ];
  const screenPoint = new THREE.Vector3();
  function propPoint(x, z, height) {
    return new THREE.Vector3(x, camp.heightAt(x, z) + height, z);
  }
  return {
    get running() { return sent; },
    get letterPosition() { return letter.position; },
    aimAt(spell, caster, pointer, camera) {
      let closest = null;
      let bestDistance = pointer.touch ? 36 : 28;
      for (const target of spellTargets) {
        if (target.spell !== spell || !target.available() || target.point.distanceTo(caster) > target.range) continue;
        screenPoint.copy(target.point).project(camera);
        if (screenPoint.z < -1 || screenPoint.z > 1) continue;
        const pixels = Math.hypot((screenPoint.x - pointer.x) * innerWidth / 2, (screenPoint.y - pointer.y) * innerHeight / 2);
        if (pixels >= bestDistance) continue;
        bestDistance = pixels;
        closest = target;
      }
      return closest;
    },
    inspectLocations(camera) {
      const locations = spellTargets.map(({ id, point }) => ({ id, point }));
      locations.push({ id: 'bell', point: bellStand.position }, { id: 'mail', point: mailbox.position });
      return locations.map(({ id, point }) => {
        screenPoint.copy(point).project(camera);
        return { id, x: point.x, z: point.z, screen: {
          x: (screenPoint.x + 1) * innerWidth / 2, y: (1 - screenPoint.y) * innerHeight / 2,
        } };
      });
    },
    floor(x, z, ground) {
      if (!active || !grown) return ground;
      for (const leaf of leaves) {
        if (onLeaf(leaf, x, z)) {
          ground = Math.max(ground, leaf.position.y + 0.08);
        }
      }
      return ground;
    },
    reset(enabled) {
      active = root.visible = enabled;
      for (const key of Object.keys(SITES)) repairs[key] = false;
      rods.fill(false);
      grown = resinMelted = found = sent = reply = false;
      bloom = flight = spark = time = 0;
      for (const leaf of leaves) leaf.visible = false;
      letter.visible = secondLamp.visible = false;
      tongue.visible = rosin.visible = true;
      wheel.rotation.z = -0.22;
      lid.rotation.x = 0;
      for (const material of [...Object.values(glow), ...wires]) material.emissiveIntensity = 0.2;
      glow.bank.emissiveIntensity = 0.7;
    },
    snapshot() {
      return { count: Object.values(repairs).filter(Boolean).length, ready: ready(), repairs: { ...repairs }, rods: [...rods], grown, found, sent, reply, arrived: sent && flight >= 1 };
    },
    nearby(position) {
      if (!active) return null;
      if (distance(position, WHEEL) <= 2.6) {
        if (sent) return null;
        return { site: 'mail', usable: ready(), label: ready() ? '启动风车' : '风路还未接通' };
      }
      if (grown && !repairs.reeds && distance(position, REED_BELL) <= 1.55) {
        const onBridge = leaves.some(leaf => onLeaf(leaf, position.x, position.z) && position.y >= leaf.position.y - 0.06);
        return { site: 'reeds', usable: onBridge, label: onBridge ? '取回铃舌' : '踏上叶桥取回铃舌' };
      }
      if (!found && distance(position, [pocket.position.x, pocket.position.z]) <= 2.0) {
        return { site: 'cache', usable: resinMelted, label: resinMelted ? '打开木匣' : '木匣 · 锁扣被松脂封住了' };
      }
      return null;
    },
    interact(site) {
      if (site === 'reeds' && grown && !repairs.reeds) {
        tongue.visible = false;
        return repair('reeds');
      }
      if (site === 'cache' && resinMelted && !found) {
        found = true;
        return hint('木匣里是旧信差的铜徽章。「送到的人，替下一个人留一盏灯。」');
      }
      return null;
    },
    cast(spell, point, player) {
      if (!active) return null;
      if (distance(point, [SITES.vane.x, SITES.vane.z]) < 2.0 && distance(player, [SITES.vane.x, SITES.vane.z]) < 17 && !repairs.vane) {
        return spell === 'gust' ? repair('vane') : hint(SITES.vane.hint);
      }
      if (distance(point, SEEDS) < 2.5 && distance(player, SEEDS) < 15 && !grown) {
        if (spell !== 'grow') return spell === 'gust' ? null : hint(SITES.reeds.hint);
        grown = true;
        pulse(...SEEDS, SITES.reeds.color);
        return hint('叶桥长出来了。走向水里的铜铃，把铃舌取回来。');
      }
      const index = RODS.findIndex(rod => distance(point, rod) < 2.0 && distance(player, rod) < 18);
      if (index !== -1 && !rods[index]) {
        if (spell !== 'bolt') return spell === 'gust' ? null : hint(SITES.relay.hint);
        rods[index] = true;
        rodLamps[index].material.emissiveIntensity = 2.0;
        pulse(...RODS[index], SITES.relay.color, 2.4);
        return rods.every(Boolean) ? repair('relay') : hint('一根引雷柱通电了，铜线另一端还有一根。');
      }
      if (spell === 'fire' && distance(point, [pocket.position.x, pocket.position.z]) < 1.85 && !resinMelted) {
        resinMelted = true;
        rosin.visible = false;
        pulse(pocket.position.x, pocket.position.z, '#ffd08c');
        return hint('松脂融开了，走近看看木匣。');
      }
      return null;
    },
    send(addReply) {
      if (sent || !ready()) return;
      reply = addReply;
      sent = true;
      letter.position.copy(path.v0);
      letter.visible = true;
      glow.mail.emissiveIntensity = 0.7;
      pulse(...WHEEL, '#ffcf80', 1.55);
    },
    update(dt) {
      if (!active || dt <= 0) return;
      time += dt;
      keeper.update(dt, {});
      for (const strip of banners) ripple(strip, time);
      if (repairs.vane) {
        wheel.rotation.z -= dt * 2.7;
        glow.vane.emissiveIntensity = 1.1;
      }
      if (grown && bloom < 1) {
        bloom = Math.min(1, bloom + dt * 1.12);
        let index = 0;
        for (const leaf of leaves) {
          const t = Math.max(0, Math.min(1, bloom * 1.54 - index++ * 0.18));
          leaf.visible = t > 0;
          leaf.scale.setScalar(Math.max(0.01, 1 - (1 - t) ** 3));
        }
        glow.reeds.emissiveIntensity = 1.2;
      }
      if (repairs.relay) glow.relay.emissiveIntensity = 1.5 + Math.sin(time * 6) * 0.34;
      if (found) lid.rotation.x = THREE.MathUtils.damp(lid.rotation.x, -1.13, 8, dt);
      if (ready() && !sent) glow.mail.emissiveIntensity = 1.35 + Math.sin(time * 4.8) * 0.48;
      if (sent && flight < 1) {
        flight = Math.min(1, flight + dt / 4.2);
        path.getPoint(flight, letter.position);
        letter.rotation.set(0.2 + Math.sin(time * 9) * 0.27, 0.32 + flight * Math.PI, -0.26 + Math.cos(time * 5) * 0.26);
        spark += dt;
        if (spark > 0.065) {
          spark = 0;
          fx.emit({ position: letter.position, count: 4, color: '#ffdf9b', size: [0.045, 0.12], life: [0.45, 0.85], speed: [0.18, 0.7] });
        }
        if (flight >= 1) {
          letter.visible = false;
          secondLamp.visible = reply;
          glow.bank.emissiveIntensity = 2.4;
          pulse(...FAR_BANK, '#ffda7c', 1.82);
          return { arrived: true, reply };
        }
      }
      return null;
    },
  };
}
