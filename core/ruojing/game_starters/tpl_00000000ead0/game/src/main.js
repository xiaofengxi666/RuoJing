// 风吟草甸 — 入口：装配场景、玩家、法术、石灯与界面，驱动唯一的游戏循环。
import * as THREE from 'three';
import { createMeadow } from '../vendor/ruojing-meadow.js';
import { createSpellFx } from '../vendor/ruojing-spellfx.js';
import { createAudio } from './audio.js';
import { QUALITY, RULES, SPELLS } from './config.js';
import { createInput } from './input.js';
import { createUi, loadSettings, saveSettings } from './ui.js';
import { createWizard } from './wizard.js';
import { createWindmill } from './windmill.js';

const $ = id => document.getElementById(id);
const TAU = Math.PI * 2;
const nextFrame = () => new Promise(resolve => requestAnimationFrame(resolve));
const coarse = matchMedia('(pointer: coarse)').matches;
const settings = loadSettings();
const audio = createAudio(settings);
const game = { phase: 'loading', mode: 'trial', spell: 0, charge: 0, charging: false, cooldowns: SPELLS.map(() => 0),
  timeLeft: RULES.trialSeconds, elapsed: 0, casts: 0, lit: 0, walked: 0, quality: 'high' };
const player = { position: new THREE.Vector3(0, 0, 2), velocity: new THREE.Vector3(), vy: 0, grounded: true, facing: Math.PI, stride: 0, pose: 0 };
const view = { yaw: 0, pitch: 0.17, distance: coarse ? 6.9 : 5.25, menuAngle: 0.32 };
const aim = { point: new THREE.Vector3(), distance: 0 };
let renderer, scene, camera, meadow, sails, fx, wizard, lanterns, reticle, input, ui, castWasHeld = false, autoLevel = coarse ? 'medium' : 'high';
let trialClockUpdatedAt = 0;

// ---- 界面与输入回调 ----
const actions = {
  start(mode) { startRun(mode); },
  resume() { resume(); },
  restart() { startRun(game.mode); },
  title() { toTitle(); },
  spell(index) { onAction('spell:' + index); },
  setting(key, value) {
    settings[key] = value;
    saveSettings(settings);
    audio.applySettings();
    applyQuality();
    ui.hud.setHint(settings.hints);
    ui.refresh();
  },
};
function onAction(action) {
  if (action === 'pause') {
    if (game.phase === 'playing') pause();
    else if (!ui.back() && game.phase === 'paused') resume();
    return;
  }
  if (action === 'mute') { actions.setting('sound', !settings.sound); ui.hud.toast(settings.sound ? '声音已开启' : '已静音'); return; }
  if (game.phase !== 'playing') return;
  if (action === 'jump') { if (player.grounded) { player.vy = RULES.jumpSpeed; player.grounded = false; } }
  else if (action === 'reset') restoreMeadow();
  else if (action === 'hints') actions.setting('hints', !settings.hints);
  else if (action === 'next' || action === 'prev') selectSpell((game.spell + (action === 'next' ? 1 : SPELLS.length - 1)) % SPELLS.length);
  else if (action.startsWith('spell:')) selectSpell(Number(action.slice(6)));
}
function selectSpell(index) {
  if (index === game.spell) return;
  game.spell = index; game.charge = 0; game.charging = false;
  audio.charge(0); audio.select(index);
  ui.hud.setSpell(index);
  wizard.setSpellColor(SPELLS[index].color);
  reticle.material.color.set(SPELLS[index].color);
}

// ---- 流程 ----
function resetWorld() {
  meadow.reset(); fx.clear();
  for (const lantern of lanterns) setLantern(lantern, false);
  game.lit = 0;
  ui.hud.setLanterns(0, lanterns.length);
}
function startRun(mode) {
  resetWorld();
  Object.assign(game, { phase: 'playing', mode, timeLeft: RULES.trialSeconds, elapsed: 0, casts: 0, walked: 0, charge: 0, charging: false });
  game.cooldowns.fill(0);
  player.position.set(0, meadow.heightAt(0, 2), 2); player.velocity.set(0, 0, 0); player.vy = 0; player.grounded = true; player.facing = Math.PI;
  view.yaw = 0; view.pitch = 0.17;
  player.stride = player.pose = 0;
  selectSpell(0);
  castWasHeld = true;   // 点菜单的那一下不算施法
  input.release(); input.lock();
  ui.closeAll();
  ui.hud.show(true);
  ui.hud.setTime(mode === 'trial' ? game.timeLeft : null);
  ui.hud.setHint(settings.hints);
  ui.hud.toast(mode === 'trial' ? '点亮全部石灯' : '自由漫步：随意施法，R 复原草甸');
  placeCamera(1);
  trialClockUpdatedAt = performance.now();
}
function pause() {
  if (game.phase !== 'playing') return;
  updatePlayClock(performance.now());
  if (game.phase === 'lost') return;
  game.phase = 'paused'; game.charging = false; game.charge = 0;
  audio.charge(0);
  input.release(); input.unlock();
  ui.open('pause');
}
function resume() {
  if (game.phase !== 'paused') return;
  game.phase = 'playing';
  castWasHeld = true;
  input.lock();
  ui.closeAll();
  trialClockUpdatedAt = performance.now();
}
function toTitle() {
  game.phase = 'menu';
  input.release(); input.unlock();
  audio.charge(0);
  ui.closeAll();
  ui.hud.show(false);
  ui.open('main');
}
function finish(won) {
  game.phase = won ? 'won' : 'lost';
  input.release(); input.unlock();
  audio.charge(0);
  won ? audio.win() : audio.lose();
  ui.open('result', { won, lit: game.lit, total: lanterns.length, time: ui.clock(game.elapsed), left: ui.clock(game.timeLeft),
    scorched: meadow.stats().scorched, casts: game.casts });
}
function restoreMeadow() {
  meadow.reset(); fx.clear();
  if (game.mode === 'free') { for (const lantern of lanterns) setLantern(lantern, false); game.lit = 0; ui.hud.setLanterns(0, lanterns.length); }
  audio.growth();
  ui.hud.toast('草甸复原了');
}

// ---- 石灯 ----
function buildLanterns() {
  const stone = new THREE.MeshStandardMaterial({ color: '#808481', roughness: 0.96, flatShading: true });
  const copper = new THREE.MeshStandardMaterial({ color: '#ae8254', metalness: 0.28, roughness: 0.53 });
  const stoneGeometry = new THREE.DodecahedronGeometry(1, 0), crystalGeometry = new THREE.OctahedronGeometry(0.34);
  const hoop = new THREE.TorusGeometry(0.55, 0.046, 7, 36);
  const pillar = new THREE.LatheGeometry([[0.43, 0], [0.36, 0.18], [0.27, 0.3], [0.22, 1.85], [0.28, 2.07], [0.14, 2.22]]
    .map(([r, y]) => new THREE.Vector2(r, y)), 7);
  const bell = new THREE.CylinderGeometry(0.045, 0.09, 0.62, 8);
  const beamGeometry = new THREE.ConeGeometry(0.24, 10, 18, 1, true).translate(0, 5, 0);
  return Array.from({ length: RULES.lanterns }, (_, i) => {
    const angle = i / RULES.lanterns * TAU + 0.5 + Math.sin(i * 12.9898) * 0.35, radius = 22 + (i * 37) % 30;
    let x = i === 0 ? 0.8 : Math.cos(angle) * radius, z = i === 0 ? -13.5 : Math.sin(angle) * radius;
    for (let tries = 0; tries < 12 && meadow.obstacles.some(o => Math.hypot(o.x - x, o.z - z) < o.radius + 2.2); tries++) { x += 1.7; z -= 1.3; }
    const group = new THREE.Group();
    group.position.set(x, meadow.heightAt(x, z), z);
    [[1.48, 0.28, 0.14], [1.16, 0.16, 0.40]].forEach(([size, height, y], k) => {
      const rock = new THREE.Mesh(stoneGeometry, stone);
      rock.scale.set(size, height, size); rock.position.y = y; rock.rotation.y = k * 1.3 + i;
      rock.castShadow = rock.receiveShadow = true;
      group.add(rock);
    });
    for (const side of [-1, 1]) {
      const pier = new THREE.Mesh(pillar, stone);
      pier.position.set(side * 0.79, 0.36, 0);
      pier.rotation.z = -side * 0.12; pier.castShadow = pier.receiveShadow = true; group.add(pier);
    }
    const arch = new THREE.Mesh(hoop, copper);
    arch.scale.set(1.62, 1.62, 1.62); arch.position.y = 2.05; arch.castShadow = true; group.add(arch);
    for (const side of [-1, 0, 1]) {
      const chime = new THREE.Mesh(bell, copper);
      chime.position.set(side * 0.32, 1.23 - Math.abs(side) * 0.09, 0); group.add(chime);
    }
    const crystal = new THREE.Mesh(crystalGeometry, new THREE.MeshStandardMaterial({ metalness: 0.2, roughness: 0.27 }));
    crystal.position.y = 2.15;
    crystal.scale.set(0.67, 1.45, 0.67);
    const beam = new THREE.Mesh(beamGeometry, new THREE.MeshBasicMaterial({ transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
      side: THREE.DoubleSide, fog: false }));
    beam.position.y = 2.3;
    group.add(crystal, beam);
    scene.add(group);
    meadow.obstacles.push({ x, z, radius: 1.15 });
    return { index: i, x, z, group, crystal, beam, lit: false, top: new THREE.Vector3(x, group.position.y + 2.15, z) };
  });
}
function setLantern(lantern, lit) {
  lantern.lit = lit;
  lantern.crystal.material.color.set(lit ? '#ffd27a' : '#67b7c6');
  lantern.crystal.material.emissive.set(lit ? '#ffa630' : '#26778a').multiplyScalar(lit ? 1.8 : 0.56);
  lantern.beam.material.color.set(lit ? '#ffc766' : '#7fb4ff');
  lantern.beam.material.opacity = lit ? 0.22 : 0.045;
}
function lightNear(point) {
  for (const lantern of lanterns) {
    if (lantern.lit || Math.hypot(lantern.x - point.x, lantern.z - point.z) > RULES.lightRadius) continue;
    setLantern(lantern, true);
    game.lit++;
    fx.emit({ position: lantern.top, count: 50, speed: [1, 5], up: 2.5, color: '#fff3c0', colorEnd: '#ffb23c', size: [0.08, 0.2], sizeEnd: 0.02, life: [0.6, 1.5], gravity: 3, drag: 0.8 });
    fx.flash(lantern.top, '#ffbf66', 155, 0.72);
    audio.lantern(lantern.index);
    ui.hud.setLanterns(game.lit, lanterns.length);
    ui.hud.toast(game.lit === lanterns.length ? '石灯全部点亮' : `点亮石灯 ${game.lit} / ${lanterns.length}`);
  }
  if (game.lit === lanterns.length && game.mode === 'trial' && game.phase === 'playing') finish(true);
}

// ---- 相机与瞄准 ----
const forward = new THREE.Vector3(), right = new THREE.Vector3(), lookDir = new THREE.Vector3(), wanted = new THREE.Vector3(), probe = new THREE.Vector3();
function placeCamera(blend) {
  const cosPitch = Math.cos(view.pitch);
  forward.set(-Math.sin(view.yaw), 0, -Math.cos(view.yaw));
  right.set(-forward.z, 0, forward.x);
  lookDir.set(forward.x * cosPitch, -Math.sin(view.pitch), forward.z * cosPitch);
  wanted.copy(player.position).setY(player.position.y + 1.6).addScaledVector(right, 0.8).addScaledVector(lookDir, -view.distance);
  wanted.y = Math.max(wanted.y, meadow.heightAt(wanted.x, wanted.z) + 0.45);
  camera.position.lerp(wanted, blend);
  const shake = fx.trauma * fx.trauma * 0.45;
  camera.position.x += (Math.random() - 0.5) * shake; camera.position.y += (Math.random() - 0.5) * shake;
  camera.lookAt(probe.copy(camera.position).add(lookDir));
}
function updateAim() {
  // 沿准星方向步进到地面，再二分收敛；指向天空时取最远距离处的地面。
  const reach = RULES.aimRange + view.distance;
  let low = 1.5, high = reach, hit = false;
  for (let t = 1.5; t <= reach; t += 0.7) {
    probe.copy(camera.position).addScaledVector(lookDir, t);
    if (probe.y <= meadow.heightAt(probe.x, probe.z)) { high = t; hit = true; break; }
    low = t;
  }
  for (let i = 0; hit && i < 5; i++) {
    const mid = (low + high) / 2;
    probe.copy(camera.position).addScaledVector(lookDir, mid);
    if (probe.y <= meadow.heightAt(probe.x, probe.z)) high = mid; else low = mid;
  }
  aim.point.copy(camera.position).addScaledVector(lookDir, high);
  aim.point.y = meadow.heightAt(aim.point.x, aim.point.z);
  aim.distance = Math.hypot(aim.point.x - player.position.x, aim.point.z - player.position.z);
}

// ---- 施法 ----
function spend(index) { game.cooldowns[index] = SPELLS[index].cooldown; game.casts++; player.pose = 0.4; }
function castFire(power) {
  const from = wizard.staffTip().clone(), flight = THREE.MathUtils.clamp(from.distanceTo(aim.point) / (20 + power * 8), 0.3, 2.4);
  // 按飞行时间反推初速度，火球正好落在准星处。
  const velocity = aim.point.clone().sub(from).divideScalar(flight);
  velocity.y += 0.5 * 9 * flight;
  fx.fireball({ from, velocity, power, gravity: 9,
    hit: p => lanterns.some(lantern => !lantern.lit && p.distanceTo(lantern.top) < 1.3),
    onHit(p, strength) {
      meadow.burn(p.x, p.z, 1.6 + strength * 2.6, 0.72 + strength * 0.45);
      meadow.shock(p.x, p.z, 0.7 + strength * 0.6);
      audio.explosion(strength, p.distanceTo(player.position));
      lightNear(p);
    } });
  audio.fireball(power);
  spend(game.spell);
}
function castInstant(spell) {
  if (spell.id === 'gust') {
    const from = player.position.clone().addScaledVector(forward, 1.4);
    fx.gust({ from, direction: forward, range: 26, onStep: p => meadow.press(p.x, p.z, 3.3, 1) });
    meadow.shock(from.x, from.z, 0.55);
    audio.gust();
  } else if (aim.distance > 50) {
    audio.fizzle();
    ui.hud.toast('太远了，走近些');
    return;
  } else if (spell.id === 'bolt') {
    fx.lightning(aim.point);
    meadow.burn(aim.point.x, aim.point.z, 1.3, 0.55);
    meadow.shock(aim.point.x, aim.point.z, 0.85);
    audio.thunder(aim.distance);
    lightNear(aim.point);
  } else {
    fx.bloom(aim.point, 6.5);
    meadow.regrow(aim.point.x, aim.point.z, 6.5);
    audio.growth();
  }
  spend(game.spell);
}

// ---- 每帧模拟 ----
const desired = new THREE.Vector3();
function simulate(dt, frame) {
  const sensitivity = 0.0024 * settings.sensitivity;
  view.yaw -= frame.lookX * sensitivity + frame.turn * dt * 2.1;
  view.pitch = THREE.MathUtils.clamp(view.pitch + frame.lookY * sensitivity * (settings.invertY ? -1 : 1), -0.4, 1.15);
  forward.set(-Math.sin(view.yaw), 0, -Math.cos(view.yaw));
  right.set(-forward.z, 0, forward.x);

  // 移动：相机朝向为前，斜向归一化，速度向目标值收敛，与帧率无关。
  desired.set(0, 0, 0).addScaledVector(right, frame.moveX).addScaledVector(forward, -frame.moveY);
  const push = Math.min(1, desired.length());
  if (push > 0) desired.normalize().multiplyScalar(push * (frame.sprint ? RULES.sprintSpeed : RULES.walkSpeed));
  player.velocity.lerp(desired, 1 - Math.exp(-dt * (player.grounded ? 11 : 3)));
  const before = player.position.clone();
  player.position.addScaledVector(player.velocity, dt);
  for (const obstacle of meadow.obstacles) {
    const dx = player.position.x - obstacle.x, dz = player.position.z - obstacle.z, gap = Math.hypot(dx, dz), reach = obstacle.radius + 0.35;
    if (gap < reach && gap > 1e-4) { player.position.x = obstacle.x + dx / gap * reach; player.position.z = obstacle.z + dz / gap * reach; }
  }
  const out = Math.hypot(player.position.x, player.position.z);
  if (out > RULES.boundary) { player.position.x *= RULES.boundary / out; player.position.z *= RULES.boundary / out; }
  const ground = meadow.heightAt(player.position.x, player.position.z);
  if (player.grounded) player.position.y = ground;
  else {
    player.vy -= RULES.gravity * dt;
    player.position.y += player.vy * dt;
    if (player.position.y <= ground) {
      if (player.vy < -5) audio.land();
      player.position.y = ground; player.vy = 0; player.grounded = true;
    }
  }
  const stepped = Math.hypot(player.position.x - before.x, player.position.z - before.z), speed = stepped / Math.max(dt, 1e-4);
  game.walked += stepped;
  if (player.grounded && (player.stride += stepped) > (frame.sprint ? 2.3 : 1.7)) {
    player.stride = 0;
    const surface = meadow.surfaceAt(player.position.x, player.position.z);
    audio.step(surface, frame.sprint);
    if (surface !== 'grass') fx.emit({ position: player.position, count: 3, speed: [0.3, 1], up: 0.8, radius: 0.2,
      color: surface === 'ash' ? '#3a3531' : '#b99a72', size: 0.25, sizeEnd: [0.6, 0.9], life: [0.4, 0.8], glow: 0, drag: 1.5, alpha: 0.35, style: 'smoke' });
  }

  // 施法：火球按住蓄力、松开掷出；其余法术按下即放。
  placeCamera(1 - Math.exp(-dt * 16));
  updateAim();
  for (let i = 0; i < game.cooldowns.length; i++) game.cooldowns[i] = Math.max(0, game.cooldowns[i] - dt);
  const spell = SPELLS[game.spell], readyToCast = game.cooldowns[game.spell] <= 0;
  if (spell.id === 'fire') {
    if (frame.cast && readyToCast && (game.charging || !castWasHeld)) {
      game.charging = true;
      game.charge = Math.min(1, game.charge + dt / 1.1);
      fx.charge(wizard.staffTip(), game.charge, spell.color);
      audio.charge(game.charge);
    } else if (game.charging) {
      castFire(0.25 + 0.75 * game.charge);
      game.charging = false; game.charge = 0;
      audio.charge(0);
    }
  } else if (frame.cast && !castWasHeld && readyToCast) castInstant(spell);
  castWasHeld = frame.cast;
  player.pose = Math.max(0, player.pose - dt);

  // 朝向：施法时面向准星，否则面向移动方向。
  const casting = game.charging || player.pose > 0;
  const heading = casting ? Math.atan2(forward.x, forward.z) : speed > 0.4 ? Math.atan2(player.velocity.x, player.velocity.z) : player.facing;
  player.facing += Math.atan2(Math.sin(heading - player.facing), Math.cos(heading - player.facing)) * Math.min(1, dt * 12);
  wizard.group.position.copy(player.position);
  wizard.group.rotation.y = player.facing;
  wizard.update(dt, { speed, airborne: !player.grounded, casting, charge: game.charge });
  meadow.pushers = [{ x: player.position.x, z: player.position.z, radius: 1.25, strength: player.grounded ? 0.7 + Math.min(0.5, speed * 0.06) : 0 }];

  // 准星落点与火焰。
  reticle.visible = spell.id !== 'gust';
  reticle.position.copy(aim.point).setY(aim.point.y + 0.3);
  reticle.scale.setScalar(spell.id === 'grow' ? 4.5 : spell.id === 'bolt' ? 0.85 : 0.48 + game.charge * 0.85);
  reticle.material.opacity = aim.distance > 50 && spell.id !== 'fire' ? 0.2 : 0.75;
  const burning = meadow.burningCells();
  for (let i = Math.min(10, burning.length); i > 0; i--) fx.flame(burning[Math.floor(Math.random() * burning.length)], 1);
  audio.setFire(Math.min(1, burning.length / 30));
  ui.hud.setCasting(game.spell, game.charge, game.cooldowns.map((left, i) => left / SPELLS[i].cooldown));
  if (settings.hints && game.walked > 8 && game.casts > 0) ui.hud.setHint(false);
}
function idle(dt) {
  // 标题与结算画面：镜头绕着巫师缓慢转动，世界继续运转。
  if (game.phase === 'paused') return;
  view.menuAngle += dt * 0.07;
  const focus = player.position;
  if (game.phase === 'menu' || game.phase === 'loading') {
    camera.position.set(focus.x + Math.sin(view.menuAngle) * 8.5, focus.y + 2.6, focus.z + Math.cos(view.menuAngle) * 8.5);
    camera.lookAt(probe.copy(focus).setY(focus.y + 1.5));
  }
  wizard.group.position.copy(player.position).setY(meadow.heightAt(player.position.x, player.position.z));
  wizard.update(dt, {});
  const burning = meadow.burningCells();
  for (let i = Math.min(8, burning.length); i > 0; i--) fx.flame(burning[Math.floor(Math.random() * burning.length)], 1);
  audio.setFire(Math.min(1, burning.length / 30));
  reticle.visible = false;
}

// ---- 画质与尺寸 ----
function applyQuality() {
  if (!meadow) return;
  game.quality = settings.quality === 'auto' ? autoLevel : settings.quality;
  const preset = QUALITY[game.quality];
  meadow.setDensity(preset.density * (coarse ? 0.8 : 1));
  meadow.sun.castShadow = preset.shadows;
  renderer.setPixelRatio(Math.min(devicePixelRatio || 1, preset.pixelRatio));
  resize();
}
function resize() {
  renderer.setSize(innerWidth, innerHeight);
  camera.aspect = innerWidth / innerHeight;
  camera.fov = innerWidth < innerHeight ? 72 : 58;   // 竖屏加宽视野
  camera.updateProjectionMatrix();
}
let slowFrames = 0, measured = 0, last = performance.now();
function watchFrameTime(seconds) {
  // 自动档：连续偏慢就降一档并提示，不自动升回，避免来回切换。
  if (settings.quality !== 'auto' || game.phase === 'paused' || game.phase === 'loading' || document.hidden) return;
  measured++;
  if (seconds > 1 / 30) slowFrames++;
  if (measured < 90) return;
  const slow = slowFrames > 54;
  measured = slowFrames = 0;
  if (!slow || autoLevel === 'low') return;
  autoLevel = autoLevel === 'high' ? 'medium' : 'low';
  applyQuality();
  if (game.phase === 'playing') ui.hud.toast(`画质已自动调为「${autoLevel === 'medium' ? '中' : '低'}」`);
}
function updatePlayClock(time) {
  // 画面掉帧时缩短物理步长，试炼仍按实际游玩时间结算。
  const clockTime = Math.max(time, trialClockUpdatedAt);
  game.elapsed += (clockTime - trialClockUpdatedAt) / 1000;
  trialClockUpdatedAt = clockTime;
  if (game.mode === 'trial') {
    game.elapsed = Math.min(game.elapsed, RULES.trialSeconds);
    game.timeLeft = RULES.trialSeconds - game.elapsed;
    ui.hud.setTime(game.timeLeft);
    if (game.timeLeft === 0) finish(false);
  }
}
function frame(time) {
  const elapsed = Math.max(0, (time - last) / 1000), dt = Math.min(elapsed, 0.05);
  last = time;
  const sample = input.sample();
  if (game.phase === 'playing') updatePlayClock(time);
  if (game.phase === 'playing') simulate(dt, sample); else idle(dt);
  const worldDt = game.phase === 'paused' ? 0 : dt;
  sails.rotation.z += worldDt * 0.23;
  for (const lantern of lanterns) lantern.crystal.rotation.y += worldDt * (lantern.lit ? 1.2 : 0.47);
  meadow.update(worldDt, camera, player.position);
  fx.update(worldDt, camera, renderer.domElement.height);
  audio.update(dt);
  renderer.render(scene, camera);
  watchFrameTime(elapsed);
}

// ---- 启动：分阶段装配，进度条反映真实进度 ----
async function boot() {
  ui = createUi({ settings, audio, actions });
  ui.hud.setDevice(coarse ? 'touch' : 'keyboard');
  ui.setProgress(0.1, '唤醒草甸');
  await nextFrame();
  try {
    renderer = new THREE.WebGLRenderer({ antialias: !coarse, powerPreference: 'high-performance' });
  } catch {
    ui.loadingFailed('当前浏览器无法启用 WebGL，无法进入草甸');
    return;
  }
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  $('view').appendChild(renderer.domElement);
  scene = new THREE.Scene();
  camera = new THREE.PerspectiveCamera(58, innerWidth / innerHeight, 0.1, 1200);
  meadow = createMeadow(scene, { seed: 7, blades: coarse ? 36000 : 75000, flowers: coarse ? 7500 : 13500, shadowMapSize: coarse ? 1024 : 2048 });
  sails = createWindmill(scene, meadow);
  ui.setProgress(0.45, '放出风');
  await nextFrame();
  fx = createSpellFx(scene, { heightAt: meadow.heightAt });
  wizard = createWizard();
  wizard.setSpellColor(SPELLS[0].color);
  scene.add(wizard.group);
  lanterns = buildLanterns();
  reticle = new THREE.Mesh(new THREE.RingGeometry(0.94, 1, 48).rotateX(-Math.PI / 2), new THREE.MeshBasicMaterial({ color: SPELLS[0].color,
    transparent: true, opacity: 0.59, depthTest: true, depthWrite: false, blending: THREE.AdditiveBlending, fog: false }));
  reticle.renderOrder = 4;
  reticle.visible = false;
  scene.add(reticle);
  ui.setProgress(0.7, '立起石灯');
  await nextFrame();
  input = createInput({ canvas: renderer.domElement, initialDevice: coarse ? 'touch' : 'keyboard',
    active: () => game.phase === 'playing', onAction,
    onSuspend: () => { if (game.phase === 'playing') pause(); }, onDevice: kind => ui.hud.setDevice(kind),
    touch: { stickZone: $('stick-zone'), stick: $('stick'), knob: $('knob'), lookZone: $('look-zone'), cast: $('btn-cast'), jump: $('btn-jump'), next: $('btn-next') } });
  $('pause-btn').addEventListener('click', () => { audio.unlock(); pause(); });
  addEventListener('resize', resize);
  document.addEventListener('visibilitychange', () => { if (document.hidden) { if (game.phase === 'playing') pause(); audio.suspend(); } else audio.resume(); });
  resetWorld();
  ui.hud.setSpell(0);
  applyQuality();
  player.position.y = meadow.heightAt(player.position.x, player.position.z);
  idle(0);
  renderer.compile(scene, camera);
  ui.setProgress(0.9, '点亮天空');
  await nextFrame();
  renderer.render(scene, camera);
  ui.setProgress(1, '准备好了');
  await nextFrame();
  game.phase = 'menu';
  last = performance.now();
  renderer.setAnimationLoop(frame);
  ui.ready(() => { audio.unlock(); toTitle(); });
  window.__ruojingReady = true;
}

// 只读状态快照，供试玩与验收读取；不改变任何状态。
window.__ruojingInspect = () => ({
  phase: game.phase, mode: game.mode, spell: SPELLS[game.spell].id, charge: Number(game.charge.toFixed(2)),
  lit: game.lit, total: lanterns?.length ?? RULES.lanterns, timeLeft: Math.max(0, Math.ceil(game.timeLeft)), casts: game.casts,
  player: { x: Number(player.position.x.toFixed(2)), y: Number(player.position.y.toFixed(2)), z: Number(player.position.z.toFixed(2)), grounded: player.grounded },
  camera: { yaw: Number(view.yaw.toFixed(3)), pitch: Number(view.pitch.toFixed(3)) },
  aim: { x: Number(aim.point.x.toFixed(2)), z: Number(aim.point.z.toFixed(2)) },
  stoneLights: lanterns?.map(({ x, z, lit }) => ({ x, z, lit })) ?? [],
  meadow: meadow ? meadow.stats() : { burning: 0, scorched: 0 }, particles: fx?.particles ?? 0, quality: game.quality,
  sound: settings.sound, music: settings.music,
});

boot().catch(error => {
  console.error(error);
  $('loading-label').textContent = '草甸没能醒来：' + (error?.message ?? error);
  $('loading').classList.add('failed');
});
