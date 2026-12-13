// 风吟草甸 — 入口：装配场景、玩家、法术、石灯与界面，驱动唯一的游戏循环。
import * as THREE from 'three';
import { GLTFLoader } from '../vendor/three/addons/loaders/GLTFLoader.js';
import { createMeadow } from '../vendor/ruojing-meadow.js';
import { createSpellFx } from '../vendor/ruojing-spellfx.js';
import { createAudio } from './audio.js';
import { CAMP, campClearing, campElevation, createCamp } from './camp.js';
import { HERO, QUALITY, RULES, SPELLS } from './config.js';
import { createInput } from './input.js';
import { createUi, loadSettings, saveSettings } from './ui.js';
import { createHero, renderCutout, renderPortrait } from './hero.js';
import { createPost } from './post.js';
import { createWindmill } from './windmill.js';
import { createExplore, regionAt, REWARD } from './explore.js';
import { createKeeper } from './wizard.js';
import { makeTreeFadeable, updateFade } from './occlusion.js';
import { dialogueNode } from './story.js';
import { createStoryWorld } from './story-world.js';

const $ = id => document.getElementById(id);
const TAU = Math.PI * 2;
const CAMP_LANTERNS = [[CAMP.rune.x, CAMP.rune.z], [13.5, 8.6], [3.2, -22], [24, -8], [-24, 1.4], [-12, 25]];
const START_PITCH = 0.66, START_YAW = -0.43;
const nextFrame = () => new Promise(resolve => requestAnimationFrame(resolve));
const coarse = matchMedia('(pointer: coarse)').matches;
const settings = loadSettings();
const audio = createAudio(settings);
const game = { phase: 'loading', mode: 'trial', spell: 0, charge: 0, charging: false, cooldowns: SPELLS.map(() => 0),
  timeLeft: RULES.trialSeconds, elapsed: 0, casts: 0, practiceHits: 0, lit: 0, quality: settings.quality === 'auto' ? 'high' : settings.quality,
  hp: HERO.maxHp, mp: HERO.maxMp, level: 1, xp: 0, region: '' };
// 等级越高，生命与法力上限越大。
const maxHpAt = level => HERO.maxHp + (level - 1) * HERO.levelHpBonus;
const maxMpAt = level => HERO.maxMp + (level - 1) * HERO.levelMpBonus;
const player = { position: new THREE.Vector3(CAMP.spawn.x, 0, CAMP.spawn.z), velocity: new THREE.Vector3(), vy: 0, grounded: true, airStepUsed: false, facing: Math.PI, stride: 0, pose: 0 };
const view = { yaw: START_YAW, pitch: START_PITCH, distance: 12.5, inset: 0 };
const aim = { point: new THREE.Vector3(), distance: 0 };
let renderer, post, scene, camera, meadow, camp, sails, fx, wizard, lanterns, reticle, input, ui, explore, nearbyInteract = null, castWasHeld = false, autoLevel = coarse ? 'medium' : 'high';
let trialClockUpdatedAt = 0;
let storyWorld, currentDialogue = null, millSpeed = 0;
const noMapMarkers = [];

// ---- 界面与输入回调 ----
const actions = {
  start(mode) { startRun(mode); },
  resume() { resume(); },
  restart() { startRun(game.mode); },
  title() { toTitle(); },
  spell(index) { onAction('spell:' + index); },
  interact() { onAction('interact'); },
  storyAdvance(choice) { advanceStory(choice); },
  storySkip() { skipStory(); },
  panel(name) {
    pause();
    if (game.phase === 'paused') ui.open(name);
  },
  mute() { onAction('mute'); },
  setting(key, value) {
    settings[key] = value;
    saveSettings(settings);
    audio.applySettings();
    if (key === 'quality') applyQuality();
    ui.hud.setSound(settings.sound);
    ui.refresh();
  },
};
function onAction(action) {
  if (game.phase === 'dialogue' || game.phase === 'delivery') return;
  if (action === 'pause') {
    if (game.phase === 'playing') pause();
    else if (!ui.back() && game.phase === 'paused') resume();
    return;
  }
  if (action === 'mute') { actions.setting('sound', !settings.sound); ui.hud.toast(settings.sound ? '声音已开启' : '已静音'); return; }
  if (game.phase !== 'playing') return;
  if (action === 'jump') {
    if (player.grounded) {
      player.vy = RULES.jumpSpeed;
      player.grounded = false;
    } else if (explore.windTrail.windstep && !player.airStepUsed) {
      player.airStepUsed = true;
      player.vy = RULES.jumpSpeed;
      fx.emit({ position: player.position, count: 32, speed: [1.2, 3.6], up: -1.4, radius: 0.55, color: '#d6ffdf',
        colorEnd: '#6dd8bb', size: [0.12, 0.24], sizeEnd: 0.02, life: [0.3, 0.7], style: 'leaf' });
      audio.gust();
    }
  }
  else if (action === 'interact') tryInteract();
  else if (action === 'reset') restoreMeadow();
  else if (action === 'hints') actions.setting('hints', !settings.hints);
  else if (action === 'next' || action === 'prev') selectSpell((game.spell + (action === 'next' ? 1 : SPELLS.length - 1)) % SPELLS.length);
  else if (action.startsWith('spell:')) selectSpell(Number(action.slice(6)));
}
// 交互：拾取/开箱/激活锚点，由 E 键或触屏交互按钮触发。
function tryInteract() {
  if (game.phase !== 'playing' || !nearbyInteract?.usable) return;
  if (nearbyInteract.site) {
    if (nearbyInteract.site === 'mail') openStory('dispatch');
    else announceStory(storyWorld.interact(nearbyInteract.site));
    nearbyInteract = null;
    return;
  }
  const result = explore.interact(nearbyInteract);
  if (!result) return;
  gainXp(result.xp);
  if (result.type === 'windChest') { audio.win(); ui.hud.toast(`习得踏风，空中可再跳一次 · +${result.xp} 经验`); }
  else if (result.type === 'chest') { audio.lantern(2); ui.hud.toast(`打开宝箱，获得 ${result.xp} 探索经验`); }
  else { audio.lantern(4); ui.hud.toast(`${result.name}已激活`); }
  nearbyInteract = null;
  refreshExplore();
}
function openStory(id) {
  game.phase = 'dialogue';
  currentDialogue = id;
  game.charging = false;
  game.charge = 0;
  player.velocity.set(0, 0, 0);
  audio.charge(0);
  input.release();
  castWasHeld = false;
  ui.hud.clearToast();
  ui.hud.show(false);
  ui.showDialogue(id);
}
function closeStory(phase = 'playing') {
  currentDialogue = null;
  game.phase = phase;
  trialClockUpdatedAt = performance.now();
  ui.closeDialogue();
  ui.hud.show(phase === 'playing');
  if (phase === 'playing') placeCamera(1);
}
function dispatchLetter(choice) {
  closeStory('delivery');
  storyWorld.send(choice === 'reply');
  ui.hud.setStory(storyWorld.snapshot());
  audio.win();
}
function advanceStory(choice) {
  if (!currentDialogue) return;
  const node = dialogueNode(currentDialogue);
  if (node.choices) {
    const selected = node.choices.find(option => option.id === choice);
    if (selected) dispatchLetter(selected.id);
  } else if (node.next) openStory(node.next);
  else {
    closeStory();
    if (storyWorld.running) ui.hud.toast('信已送达。你可以继续在草甸漫步。');
  }
}
function skipStory() {
  if (currentDialogue === 'dispatch') dispatchLetter('seal');
  else if (currentDialogue) closeStory();
}
function announceStory(event) {
  if (!event || game.mode !== 'story' || game.phase !== 'playing') return;
  if (event.repair) {
    audio.lantern(event.repair === 'vane' ? 1 : event.repair === 'reeds' ? 2 : 4);
    gainXp(85);
  }
  const progress = storyWorld.snapshot();
  ui.hud.setStory(progress);
  ui.hud.toast(progress.ready && event.repair ? '三段风路已经接通。回到风车脚下寄信。' : event.hint);
}
// 经验满则升级：生命法力回满、上限提升。
function gainXp(amount) {
  game.xp += amount;
  while (game.xp >= HERO.xpPerLevel) {
    game.xp -= HERO.xpPerLevel;
    game.level++;
    game.hp = maxHpAt(game.level);
    game.mp = maxMpAt(game.level);
    fx.flash(wizard.staffTip(), '#ffe9a8', 180, 0.8);
    audio.win();
    ui.hud.toast(`升到 ${game.level} 级！生命与法力提升`);
  }
}
function refreshExplore() {
  const stats = explore.stats();
  ui.hud.setExplore(stats.percent, stats.lanterns[0], stats.lanterns[1]);
}
function selectSpell(index) {
  if (index === game.spell) return;
  game.spell = index; game.charge = 0; game.charging = false;
  lastTouchTarget = null;
  audio.charge(0); audio.select(index);
  ui.hud.setSpell(index);
  wizard.setSpellColor(SPELLS[index].color);
  reticle.material.color.set(SPELLS[index].color);
}

// ---- 流程 ----
function resetWorld(mode) {
  meadow.reset(); fx.clear(); camp.reset();
  for (const lantern of lanterns) setLantern(lantern, false);
  game.lit = 0;
  explore.reset(mode);
  const storyMode = mode === 'story';
  storyWorld.reset(storyMode);
  for (const lantern of lanterns) lantern.beam.visible = !storyMode;
  millSpeed = storyMode ? 0 : 0.23;
  sails.rotation.z = 0.36;
  ui.hud.setStory(storyMode ? storyWorld.snapshot() : null);
  ui.hud.setTrail('', false);
  refreshExplore();
  ui.hud.setLanterns(0, lanterns.length);
}
function startRun(mode) {
  resetWorld(mode);
  Object.assign(game, { phase: 'playing', mode, timeLeft: RULES.trialSeconds, elapsed: 0, casts: 0, practiceHits: 0, charge: 0, charging: false,
    level: 1, xp: 0, hp: maxHpAt(1), mp: maxMpAt(1), region: '' });
  game.cooldowns.fill(0);
  currentDialogue = null;
  nearbyInteract = null;
  ui.hud.setVitals(game.hp, maxHpAt(game.level), game.mp, maxMpAt(game.level), game.level, 0);
  ui.hud.setInteract('', false);
  refreshExplore();
  const { x, z } = CAMP.spawn;
  player.position.set(x, camp.heightAt(x, z), z); player.velocity.set(0, 0, 0); player.vy = 0; player.grounded = true; player.facing = Math.PI;
  player.airStepUsed = false;
  view.yaw = START_YAW; view.pitch = START_PITCH;
  player.stride = player.pose = 0;
  selectSpell(0);
  castWasHeld = false;
  input.release();
  ui.closeAll();
  ui.hud.show(true);
  ui.hud.setTime(mode === 'trial' ? game.timeLeft : null);
  ui.hud.clearToast();
  placeCamera(1);
  trialClockUpdatedAt = performance.now();
  if (mode === 'story') openStory('arrival');
}
function pause() {
  if (game.phase !== 'playing') return;
  updatePlayClock(performance.now());
  if (game.phase === 'lost') return;
  game.phase = 'paused'; game.charging = false; game.charge = 0;
  audio.charge(0);
  input.release();
  ui.open('pause');
}
function resume() {
  if (game.phase !== 'paused') return;
  game.phase = 'playing';
  castWasHeld = false;
  ui.closeAll();
  trialClockUpdatedAt = performance.now();
}
function toTitle() {
  game.phase = 'menu';
  input.release();
  audio.charge(0);
  if (game.mode === 'story') {
    game.mode = 'trial';
    resetWorld(game.mode);
    player.position.set(CAMP.spawn.x, camp.heightAt(CAMP.spawn.x, CAMP.spawn.z), CAMP.spawn.z);
    player.facing = Math.PI;
  }
  ui.closeAll();
  ui.hud.show(false);
  ui.open('main');
}
function finish(won) {
  game.phase = won ? 'won' : 'lost';
  input.release();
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
// 石灯台主体来自 Blender 导出的 assets/lantern.glb（底座、分段砌石双柱与符文槽、铜拱、横梁与风铃、苔团与碎石），水晶和光柱仍由代码生成以便点亮时变色。
const CRYSTAL_Y = 2.74;
async function buildLanterns() {
  const { scene: model } = await new GLTFLoader().loadAsync('./assets/lantern.glb');
  model.traverse(part => {
    if (!part.isMesh) return;
    part.castShadow = part.receiveShadow = true;
    if (part.material.map) part.material.map.anisotropy = Math.min(8, renderer.capabilities.getMaxAnisotropy());
  });
  const crystalGeometry = new THREE.OctahedronGeometry(0.34);
  const beamGeometry = new THREE.ConeGeometry(0.24, 4.8, 18, 1, true).translate(0, 2.4, 0);
  return Array.from({ length: RULES.lanterns }, (_, i) => {
    const angle = i / RULES.lanterns * TAU + 0.5 + Math.sin(i * 12.9898) * 0.35, radius = 22 + (i * 37) % 30;
    let [x, z] = CAMP_LANTERNS[i] ?? [Math.cos(angle) * radius, Math.sin(angle) * radius];
    for (let tries = 0; tries < 12 && meadow.obstacles.some(o => Math.hypot(o.x - x, o.z - z) < o.radius + 2.2); tries++) { x += 1.7; z -= 1.3; }
    const group = new THREE.Group();
    group.position.set(x, camp.heightAt(x, z), z);
    const body = model.clone();
    body.rotation.y = i * 1.3;
    group.add(body);
    const crystal = new THREE.Mesh(crystalGeometry, new THREE.MeshStandardMaterial({ metalness: 0.2, roughness: 0.27 }));
    crystal.position.y = CRYSTAL_Y;
    crystal.scale.set(0.67, 1.45, 0.67);
    const beam = new THREE.Mesh(beamGeometry, new THREE.MeshBasicMaterial({ transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
      side: THREE.DoubleSide, fog: false }));
    beam.position.y = CRYSTAL_Y + 0.15;
    group.add(crystal, beam);
    scene.add(group);
    meadow.obstacles.push({ x, z, radius: 1.35 });
    return { index: i, x, z, group, crystal, beam, lit: false, top: new THREE.Vector3(x, group.position.y + CRYSTAL_Y, z) };
  });
}
function setLantern(lantern, lit) {
  lantern.lit = lit;
  lantern.crystal.material.color.set(lit ? '#ffd27a' : '#67b7c6');
  lantern.crystal.material.emissive.set(lit ? '#ffa630' : '#26778a').multiplyScalar(lit ? 1.8 : 0.56);
  lantern.beam.material.color.set(lit ? '#ffc766' : '#7fb4ff');
  lantern.beam.material.opacity = lit ? 0.28 : 0.07;
}
function lightNear(point) {
  for (const lantern of lanterns) {
    if (lantern.lit || Math.hypot(lantern.x - point.x, lantern.z - point.z) > RULES.lightRadius) continue;
    setLantern(lantern, true);
    game.lit++;
    fx.emit({ position: lantern.top, count: 50, speed: [1, 5], up: 2.5, color: '#fff3c0', colorEnd: '#ffb23c', size: [0.08, 0.2], sizeEnd: 0.02, life: [0.6, 1.5], gravity: 3, drag: 0.8 });
    fx.flash(lantern.top, '#ffbf66', 155, 0.72);
    audio.lantern(lantern.index);
    gainXp(REWARD.lantern);
    ui.hud.setLanterns(game.lit, lanterns.length);
    refreshExplore();
    if (game.mode !== 'story') ui.hud.toast(game.lit === lanterns.length ? '石灯全部点亮' : `点亮石灯 ${game.lit} / ${lanterns.length}`);
  }
  if (game.lit === lanterns.length && game.mode === 'trial' && game.phase === 'playing') finish(true);
}

// ---- 相机与瞄准 ----
const forward = new THREE.Vector3(), right = new THREE.Vector3(), headingToAim = new THREE.Vector3();
const focus = new THREE.Vector3(), wanted = new THREE.Vector3(), probe = new THREE.Vector3();
const aimRay = new THREE.Raycaster();
let lastTouchTarget = null, aimedProp = null;
function placeCamera(blend, subject = player.position) {
  const cosPitch = Math.cos(view.pitch);
  forward.set(-Math.sin(view.yaw), 0, -Math.cos(view.yaw));
  right.set(-forward.z, 0, forward.x);
  wanted.copy(subject).setY(camp.heightAt(subject.x, subject.z) + 1.15);
  if (subject !== player.position) wanted.y += Math.max(0, subject.y - wanted.y) * 0.55;
  wanted.addScaledVector(forward, 1.6).addScaledVector(right, view.inset);
  focus.lerp(wanted, blend);
  camera.position.copy(focus).addScaledVector(forward, -view.distance * cosPitch);
  camera.position.y += view.distance * Math.sin(view.pitch);
  if (game.phase === 'playing') {
    const shake = fx.trauma ** 2 * 0.34;
    camera.position.addScaledVector(right, Math.sin(game.elapsed * 73) * shake);
    camera.position.y += Math.sin(game.elapsed * 89) * shake;
  }
  camera.lookAt(focus);
  camera.updateMatrixWorld();
}
function insideAutoAimFrame(lantern) {
  const projected = probe.copy(lantern.top).project(camera);
  return Math.abs(projected.x) <= 0.9 && Math.abs(projected.y) <= 0.9 && Math.abs(projected.z) <= 1;
}
function updateAim(target) {
  if (!target) {
    aimedProp = null;
    const nearby = game.mode === 'story' ? null : lanterns.find(lantern => !lantern.lit && Math.hypot(lantern.x - player.position.x, lantern.z - player.position.z) < 8
      && (lantern.x - player.position.x) * forward.x + (lantern.z - player.position.z) * forward.z > 3
      && insideAutoAimFrame(lantern));
    if (nearby) aim.point.set(nearby.x, 0, nearby.z);
    else aim.point.copy(player.position).addScaledVector(forward, 8.5);
  } else if (!target.touch || target !== lastTouchTarget) {
    aimedProp = game.mode === 'story' ? storyWorld.aimAt(SPELLS[game.spell].id, player.position, target, camera) : null;
    if (aimedProp) aim.point.copy(aimedProp.point);
    else aimAtGround(target);
  }
  lastTouchTarget = target?.touch ? target : null;
  aim.point.y = camp.aimHeightAt(aim.point.x, aim.point.z);
  aim.distance = Math.hypot(aim.point.x - player.position.x, aim.point.z - player.position.z);
  if (aim.distance > 0.05) headingToAim.copy(aim.point).sub(player.position).setY(0).normalize();
  else headingToAim.copy(forward);
}
function aimAtGround(target) {
  // 溪面和架高的木桥都参与瞄准。
  aimRay.setFromCamera(target, camera);
  let low = 0, high = RULES.aimRange + view.distance;
  for (let t = 0.65; t < high; t += 0.65) {
    aimRay.ray.at(t, probe);
    if (probe.y <= camp.aimHeightAt(probe.x, probe.z)) { high = t; break; }
    low = t;
  }
  for (let i = 0; i < 5; i++) {
    const mid = (low + high) / 2;
    aimRay.ray.at(mid, probe);
    if (probe.y <= camp.aimHeightAt(probe.x, probe.z)) high = mid; else low = mid;
  }
  aimRay.ray.at(high, aim.point);
}

// ---- 施法 ----
function spend(index) {
  game.cooldowns[index] = SPELLS[index].cooldown; game.casts++; player.pose = 0.4;
  game.mp = Math.max(0, game.mp - SPELLS[index].cost);
}
// 法力足够才能施放；不足时提示并返回 false。
function hasMana(index) {
  if (game.mp >= SPELLS[index].cost) return true;
  audio.fizzle();
  ui.hud.toast('法力不足');
  return false;
}
function impact(point, radius) {
  const target = camp.strike(point, radius);
  if (target) {
    game.practiceHits++;
    fx.flash(target.top, '#ffd185', 48, 0.28);
  }
  lightNear(point);
}
function announceTrail(event) {
  if (!event) return;
  audio.lantern(event.tone);
  ui.hud.toast(event.text);
}
function hitSpell(spell, point, radius, caster = player.position) {
  if (game.phase !== 'playing') return;
  if (game.mode === 'story') announceStory(storyWorld.cast(spell, point, caster));
  else announceTrail(explore.windTrail.hit(spell, point, radius));
}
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
      impact(p, 1.7);
      hitSpell('fire', p, 1.6 + strength * 2.6);
    } });
  audio.fireball(power);
  spend(game.spell);
}
function castInstant(spell) {
  if (spell.id === 'gust') {
    const from = player.position.clone().addScaledVector(headingToAim, 1.4);
    const caster = player.position.clone();
    fx.gust({ from, direction: headingToAim, range: 26, onStep: p => {
      meadow.press(p.x, p.z, 3.3, 1);
      hitSpell('gust', p, 3.3, caster);
    } });
    hitSpell('gust', from, 3.3, caster);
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
    impact(aim.point, 1.7);
    hitSpell('bolt', aim.point, 3.1);
  } else {
    fx.bloom(aim.point, 6.5);
    meadow.regrow(aim.point.x, aim.point.z, 6.5);
    audio.growth();
    hitSpell('grow', aim.point, 6.5);
  }
  spend(game.spell);
}

// ---- 每帧模拟 ----
const desired = new THREE.Vector3(), before = new THREE.Vector3(), labelPoint = new THREE.Vector3();
function simulate(dt, frame) {
  const sensitivity = 0.0024 * settings.sensitivity;
  view.yaw -= frame.lookX * sensitivity + frame.turn * dt * 2.1;
  view.pitch = THREE.MathUtils.clamp(view.pitch + frame.lookY * sensitivity * (settings.invertY ? -1 : 1), 0.38, 1.12);
  forward.set(-Math.sin(view.yaw), 0, -Math.cos(view.yaw));
  right.set(-forward.z, 0, forward.x);

  // 移动：相机朝向为前，斜向归一化，速度向目标值收敛，与帧率无关。
  desired.set(0, 0, 0).addScaledVector(right, frame.moveX).addScaledVector(forward, -frame.moveY);
  const push = Math.min(1, desired.length());
  if (push > 0) desired.normalize().multiplyScalar(push * (frame.sprint ? RULES.sprintSpeed : RULES.walkSpeed));
  player.velocity.lerp(desired, 1 - Math.exp(-dt * (player.grounded ? 11 : 3)));
  before.copy(player.position);
  player.position.addScaledVector(player.velocity, dt);
  for (const obstacle of meadow.obstacles) {
    const dx = player.position.x - obstacle.x, dz = player.position.z - obstacle.z, gap = Math.hypot(dx, dz), reach = obstacle.radius + 0.35;
    if (gap < reach && gap > 1e-4) { player.position.x = obstacle.x + dx / gap * reach; player.position.z = obstacle.z + dz / gap * reach; }
  }
  camp.slide(before, player.position);
  const out = Math.hypot(player.position.x, player.position.z);
  if (out > RULES.boundary) { player.position.x *= RULES.boundary / out; player.position.z *= RULES.boundary / out; }
  const { x, z } = player.position;
  const ground = storyWorld.floor(x, z, camp.heightAt(x, z));
  if (player.grounded) player.position.y = ground;
  else {
    player.vy -= RULES.gravity * dt;
    player.position.y += player.vy * dt;
    if (player.position.y <= ground) {
      if (player.vy < -5) audio.land();
      player.position.y = ground; player.vy = 0; player.grounded = true; player.airStepUsed = false;
    }
  }
  const stepped = Math.hypot(player.position.x - before.x, player.position.z - before.z), speed = stepped / Math.max(dt, 1e-4);
  if (player.grounded && (player.stride += stepped) > (frame.sprint ? 2.3 : 1.7)) {
    player.stride = 0;
    const surface = meadow.surfaceAt(player.position.x, player.position.z);
    audio.step(surface, frame.sprint);
    if (surface !== 'grass') fx.emit({ position: player.position, count: 3, speed: [0.3, 1], up: 0.8, radius: 0.2,
      color: surface === 'ash' ? '#3a3531' : '#b99a72', size: 0.25, sizeEnd: [0.6, 0.9], life: [0.4, 0.8], glow: 0, drag: 1.5, alpha: 0.35, style: 'smoke' });
  }

  // 施法：火球按住蓄力、松开掷出；其余法术按下即放。
  placeCamera(1 - Math.exp(-dt * 11));
  updateAim(frame.target);
  for (let i = 0; i < game.cooldowns.length; i++) game.cooldowns[i] = Math.max(0, game.cooldowns[i] - dt);
  const spell = SPELLS[game.spell], readyToCast = game.cooldowns[game.spell] <= 0, enoughMana = game.mp >= spell.cost;
  const pressed = frame.cast && !castWasHeld && readyToCast;
  if (pressed && !enoughMana) { audio.fizzle(); ui.hud.toast('法力不足'); }
  const charging = spell.id === 'fire' && frame.cast && readyToCast && enoughMana && (game.charging || pressed);
  const releasing = game.charging && !charging;
  game.charging = charging;
  if (charging) game.charge = Math.min(1, game.charge + dt / 1.1);
  player.pose = Math.max(0, player.pose - dt);

  // 朝向：施法时面向准星，否则面向移动方向。
  const casting = charging || releasing || pressed || player.pose > 0;
  const heading = casting ? Math.atan2(headingToAim.x, headingToAim.z) : speed > 0.4 ? Math.atan2(player.velocity.x, player.velocity.z) : player.facing;
  player.facing += Math.atan2(Math.sin(heading - player.facing), Math.cos(heading - player.facing)) * Math.min(1, dt * 12);
  wizard.group.position.copy(player.position);
  wizard.group.rotation.y = player.facing;
  wizard.update(dt, { speed, airborne: !player.grounded, casting, charge: game.charge });
  if (charging || player.pose > 0) fx.sigil(player.position, charging ? 0.45 + game.charge * 0.55 : player.pose * 2, spell.color);
  if (charging) {
    fx.charge(wizard.staffTip(), game.charge, spell.color);
    audio.charge(game.charge);
  } else if (releasing) {
    castFire(0.25 + 0.75 * game.charge);
    game.charge = 0;
    audio.charge(0);
  } else if (pressed && spell.id !== 'fire' && enoughMana) {
    castInstant(spell);
  }
  castWasHeld = frame.cast;
  meadow.pushers = [{ x: player.position.x, z: player.position.z, radius: 1.25, strength: player.grounded ? 0.7 + Math.min(0.5, speed * 0.06) : 0 }];

  // 准星落点与火焰。
  const locked = aimedProp?.spell === spell.id && aimedProp.available();
  reticle.visible = spell.id !== 'gust' || game.mode === 'story';
  reticle.position.copy(aim.point).setY(aim.point.y + 0.075);
  reticle.scale.setScalar(locked ? 1.15 : spell.id === 'grow' ? 4.5 : spell.id === 'bolt' ? 0.85 : 0.48 + game.charge * 0.85);
  reticle.material.opacity = aim.distance > 50 && spell.id !== 'fire' ? 0.2 : 0.75;
  const burning = meadow.burningCells();
  for (let i = Math.min(10, burning.length); i > 0; i--) fx.flame(burning[Math.floor(Math.random() * burning.length)], 1);
  audio.setFire(Math.min(1, burning.length / 30));
  ui.hud.setCasting(game.spell, game.charge, game.cooldowns);

  // 探索：法力回复、物件更新与拾取、交互提示、区域发现。
  const storyMode = game.mode === 'story';
  game.mp = Math.min(maxMpAt(game.level), game.mp + HERO.mpRegen * dt);
  for (const event of explore.update(dt, player.position)) {
    if (event.type === 'crystal') {
      audio.lantern(event.index % 5); gainXp(event.xp);
      if (!storyMode) ui.hud.toast(`拾得风灵晶 +${event.xp} 经验`);
      refreshExplore();
    } else if (event.type === 'unseal' && !storyMode) { audio.growth(); ui.hud.toast('封印解除，宝箱可以打开了'); }
  }
  nearbyInteract = storyWorld.nearby(player.position) ?? explore.nearest(player.position);
  ui.hud.setInteract(nearbyInteract?.label ?? '', nearbyInteract?.usable ?? false);
  const region = regionAt(x, z);
  if (region !== game.region) {
    game.region = region;
    if (!storyMode) ui.hud.toast(`进入 · ${region}`);
  }
  const trail = explore.windTrail;
  announceTrail(trail.update(dt, player.position, game.elapsed));
  ui.hud.setTrail(settings.hints ? trail.hint(game.elapsed) : '', trail.windstep);
  ui.hud.setMap(player, storyMode ? noMapMarkers : lanterns, settings.hints ? trail.target() : null);
  ui.hud.setVitals(game.hp, maxHpAt(game.level), game.mp, maxMpAt(game.level), game.level, game.xp / HERO.xpPerLevel);

  if (storyMode) { ui.hud.setPractice(null, false); return; }
  const practice = camp.targets.find(target => Math.hypot(target.x - aim.point.x, target.z - aim.point.z) < 1.62)
    ?? camp.targets.find(target => target.hit > 0)
    ?? camp.targets.find(target => Math.hypot(target.x - player.position.x, target.z - player.position.z) < 6.2);
  if (practice) labelPoint.copy(practice.top).addScaledVector(THREE.Object3D.DEFAULT_UP, 1.0).project(camera);
  ui.hud.setPractice(practice && Math.abs(labelPoint.x) < 0.90 && Math.abs(labelPoint.y) < 0.86 ? labelPoint : null, practice?.hit > 0);
}
let menuTime = 0;
function idle(dt) {
  if (game.phase === 'paused') return;
  if (game.phase === 'menu' || game.phase === 'loading') {
    menuTime += dt;
    view.yaw = START_YAW - 0.16 + Math.sin(menuTime * 0.18) * 0.09;
    view.pitch = START_PITCH - 0.13;
    placeCamera(1);
  }
  wizard.group.position.copy(player.position);
  wizard.group.rotation.y = player.facing;
  wizard.update(dt, {});
  const burning = meadow.burningCells();
  for (let i = Math.min(8, burning.length); i > 0; i--) fx.flame(burning[Math.floor(Math.random() * burning.length)], 1);
  audio.setFire(Math.min(1, burning.length / 30));
  explore?.update(dt, null);
  reticle.visible = false;
  ui.hud.setPractice(null, false);
}

// ---- 画质与尺寸 ----
function applyQuality() {
  if (!meadow) return;
  game.quality = settings.quality === 'auto' ? autoLevel : settings.quality;
  const preset = QUALITY[game.quality];
  meadow.setDensity(preset.density);
  meadow.setShadowMapSize(Math.min(preset.shadowMap, renderer.capabilities.maxTextureSize));
  renderer.setPixelRatio(Math.min((devicePixelRatio || 1) * preset.renderScale, preset.pixelRatio));
  post.setEnabled(preset.post !== null, preset.post ?? 0);
  fx.setHdr(preset.post !== null ? 1 : 0);
  resize();
}
function resize() {
  renderer.setSize(innerWidth, innerHeight);
  post?.setSize(innerWidth * renderer.getPixelRatio(), innerHeight * renderer.getPixelRatio());
  camera.aspect = innerWidth / innerHeight;
  const portrait = camera.aspect < 0.75;
  camera.fov = portrait ? 50 : 42;
  view.distance = portrait ? 14.5 : 12.5;
  view.inset = portrait ? -0.3 : -0.2;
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
const fadeFocus = new THREE.Vector3();
function frame(time) {
  const elapsed = Math.max(0, (time - last) / 1000), dt = Math.min(elapsed, 0.05);
  last = time;
  const sample = input.sample();
  if (game.phase === 'playing') updatePlayClock(time);
  if (game.phase === 'playing') simulate(dt, sample); else idle(dt);
  const worldDt = game.phase === 'paused' ? 0 : dt;
  const storyEvent = storyWorld.update(worldDt);
  const millTarget = game.mode !== 'story' ? 0.23 : storyWorld.running ? 1.05 : 0;
  millSpeed = THREE.MathUtils.damp(millSpeed, millTarget, 1.2, worldDt);
  sails.rotation.z += worldDt * millSpeed;
  if (game.phase === 'delivery') {
    placeCamera(1 - Math.exp(-dt * 3.1), storyWorld.letterPosition);
    if (storyEvent?.arrived) {
      ui.hud.setStory(storyWorld.snapshot());
      openStory(storyEvent.reply ? 'reply' : 'seal');
    }
  }
  camp.update(worldDt);
  for (const lantern of lanterns) lantern.crystal.rotation.y += worldDt * (lantern.lit ? 1.2 : 0.47);
  meadow.update(worldDt, camera, player.position);
  fx.update(game.phase === 'dialogue' ? 0 : worldDt, camera, renderer.domElement.height);
  audio.update(dt);
  fadeFocus.copy(player.position).setY(player.position.y + 1.0);
  updateFade(camera, fadeFocus, player.position.y, (game.phase === 'playing' || game.phase === 'paused') ? 1 : 0, dt);
  post.render(scene, camera);
  watchFrameTime(elapsed);
}

// ---- 启动：分阶段装配，进度条反映真实进度 ----
async function boot() {
  ui = createUi({ settings, audio, actions });
  ui.hud.setDevice(coarse ? 'touch' : 'keyboard');
  ui.hud.setHeroName(HERO.name);
  ui.setProgress(0.1, '唤醒草甸');
  await nextFrame();
  try {
    renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: 'high-performance' });
  } catch {
    ui.loadingFailed('当前浏览器无法启用 WebGL，无法进入草甸');
    return;
  }
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFShadowMap;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.12;
  post = createPost(renderer);
  $('view').appendChild(renderer.domElement);
  scene = new THREE.Scene();
  camera = new THREE.PerspectiveCamera(45, innerWidth / innerHeight, 0.1, 1200);
  meadow = createMeadow(scene, { seed: 7, patch: 76, blades: 112000, flowers: 21000, detailedGrass: true,
    trees: 42, pines: 27, rocks: 38, bladeHeight: 0.92, bladeWidth: 0.072, shadowExtent: 24, shadowMapSize: 4096,
    clearingAt: campClearing, elevationAt: campElevation, treeLandmarks: CAMP.trees, pineLandmarks: [[-14.6, 7.5], [12.8, 11.8], [-15.9, -12.1], [15.5, -8.7]],
    ground: '#54733d', path: '#9f896b', grassBase: '#2f6a34', grassTip: '#a8d45a', dryTip: '#dccf72', sunDirection: [-0.73, 0.64, 0.30],
    haze: '#a6c8dc', fogDensity: 0.0054, treeLandmarkTints: ['#457834', '#588539', '#739347', '#3f7359', '#568051'] });
  meadow.hemisphere.color.set('#a9cdf6');
  meadow.hemisphere.groundColor.set('#a19582');
  meadow.hemisphere.intensity = 1.55;
  meadow.sun.color.set('#ffe0a8');
  meadow.sun.intensity = 3.0;
  camp = createCamp(scene, meadow);
  sails = createWindmill(scene, meadow, camp.heightAt);
  ui.setProgress(0.45, '搭建风车营地');
  await nextFrame();
  fx = createSpellFx(scene, { heightAt: camp.aimHeightAt });
  ui.setProgress(0.55, '唤来法师');
  wizard = await createHero(renderer);
  wizard.setSpellColor(SPELLS[0].color);
  renderPortrait(renderer, wizard.group, $('hero-portrait'));
  const heroArt = renderCutout(renderer, wizard.group);
  const keeper = createKeeper();
  keeper.setSpellColor('#f4d48d');
  keeper.update(0, {});
  const keeperArt = renderCutout(renderer, keeper.group, 400, 600);
  scene.add(wizard.group);
  lanterns = await buildLanterns();
  explore = createExplore({ scene, camp, meadow, lanterns, fx });
  // 营地建筑、风车和石灯挡住法师时镂空淡出。
  makeTreeFadeable(scene.getObjectByName('Windwhisper Camp'));
  makeTreeFadeable(sails.parent);
  for (const lantern of lanterns) makeTreeFadeable(lantern.group);
  storyWorld = createStoryWorld({ scene, camp, fx, keeper });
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
  resetWorld(game.mode);
  ui.hud.setSpell(0);
  ui.hud.setSound(settings.sound);
  applyQuality();
  player.position.y = camp.heightAt(player.position.x, player.position.z);
  idle(0);
  renderer.compile(scene, camera);
  ui.setProgress(0.9, '点亮营地');
  await nextFrame();
  post.render(scene, camera);
  ui.setProgress(1, '准备好了');
  await nextFrame();
  game.phase = 'menu';
  last = performance.now();
  renderer.setAnimationLoop(frame);
  ui.ready(() => toTitle(), heroArt, keeperArt);
  window.__ruojingReady = true;
}

// 只读状态快照，供试玩与验收读取；不改变任何状态。
window.__ruojingInspect = () => ({
  phase: game.phase, mode: game.mode, spell: SPELLS[game.spell].id, charge: Number(game.charge.toFixed(2)),
  lit: game.lit, total: lanterns?.length ?? RULES.lanterns, timeLeft: Math.max(0, Math.ceil(game.timeLeft)), casts: game.casts, practiceHits: game.practiceHits,
  hp: Math.round(game.hp), maxHp: maxHpAt(game.level), mp: Math.round(game.mp), maxMp: maxMpAt(game.level), level: game.level, xp: game.xp, region: game.region,
  explore: explore ? explore.stats() : null,
  windTrail: explore?.windTrail.snapshot() ?? null,
  story: storyWorld && game.mode === 'story' ? { ...storyWorld.snapshot(), dialogue: currentDialogue, millSpeed: Number(millSpeed.toFixed(2)),
    locations: storyWorld.inspectLocations(camera) } : null,
  player: { x: Number(player.position.x.toFixed(2)), y: Number(player.position.y.toFixed(2)), z: Number(player.position.z.toFixed(2)), grounded: player.grounded },
  camera: { yaw: Number(view.yaw.toFixed(3)), pitch: Number(view.pitch.toFixed(3)) },
  aim: { x: Number(aim.point.x.toFixed(2)), z: Number(aim.point.z.toFixed(2)) },
  stoneLights: lanterns?.map(({ x, z, lit }) => ({ x, z, lit })) ?? [],
  meadow: meadow ? meadow.stats() : { burning: 0, scorched: 0 }, particles: fx?.particles ?? 0, quality: game.quality,
  sound: settings.sound, music: settings.music,
});

window.__ruojingFraming = id => {
  const mesh = id === 'reticle' ? reticle : id === 'camp_crystal' ? lanterns?.[0]?.crystal : null;
  if (game.phase !== 'playing' || !mesh?.visible || !mesh.material.visible) return null;
  for (let parent = mesh.parent; parent; parent = parent.parent) if (!parent.visible) return null;
  const positions = mesh.geometry.attributes.position;
  const vertex = new THREE.Vector3();
  return Array.from({ length: positions.count }, (_, index) =>
    vertex.fromBufferAttribute(positions, index).applyMatrix4(mesh.matrixWorld).project(camera).toArray());
};

boot().catch(error => {
  console.error(error);
  $('loading-label').textContent = '草甸没能醒来：' + (error?.message ?? error);
  $('loading').classList.add('failed');
});
