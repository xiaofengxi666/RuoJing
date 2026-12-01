import {action, loadStarter, mount} from '../vendor/ruojing-starters/game.js';
import {box, groundMark, mesh, THREE, world} from '../vendor/ruojing-starters/scene.js';

const {tuning, production, image: surveyMark} = await loadStarter({
  art: 'assets/survey-livery.svg', notes: [147, 220, 247, 294, 131, 196, 220, 262],
  effect: (_, next, previous) => next.found.length > previous.found.length ? 523 : next.notice ? 165 : 294,
});

const columns = 6;
const rows = 5;
const launch = [0, 3];
const dock = [5, 0];
const beacons = [[1, 3], [3, 2], [4, 1]];
const reefs = [[2, 3], [2, 4], [4, 2], [1, 1], [0, 0], [5, 4]];
const directions = {west: [-1, 0], east: [1, 0], north: [0, -1], south: [0, 1]};
const turns = {north: Math.PI, south: 0, west: -Math.PI / 2, east: Math.PI / 2};
const same = ([x, z], [a, b]) => x === a && z === b;
const px = x => (x - 2.5) * 1.95;
const pz = z => (z - 2) * 1.95;
const fuel = s => Math.max(0, tuning.fuel_capacity - s.used);
const view = world({background: '#a5dfe4', ground: '#287c88', position: [7, 13, 14], fog: [25, 55]});

const plane = mesh(new THREE.PlaneGeometry(120, 120), '#388f9c');
plane.rotation.x = -Math.PI / 2;
view.scene.add(plane);
for (let z = 0; z < rows; z++) {
  for (let x = 0; x < columns; x++) {
    const tile = box(1.88, .035, 1.88, (x + z) % 2 ? '#589fab' : '#4e98a9', px(x), .022, pz(z));
    view.scene.add(tile);
  }
}
for (let i = 0; i < 48; i++) {
  const x = ((i * 67) % 251) / 10 - 12.5;
  const z = ((i * 31) % 239) / 10 - 12;
  if (Math.abs(x) > 6 || Math.abs(z) > 5) view.scene.add(box(.3 + (i % 5) * .13, .02, .05, '#9bd8d5', x, .039, z));
}
for (const [x, z] of reefs) {
  view.scene.add(mesh(new THREE.CylinderGeometry(.63, .91, .31, 6), '#558569', [px(x), .14, pz(z)]));
  const rock = mesh(new THREE.DodecahedronGeometry(.47, 0), '#647c73', [px(x) - .12, .33, pz(z)]);
  rock.scale.set(1.3, .84, .86);
  view.scene.add(rock);
}
const marks = beacons.map(([x, z], i) => {
  const marker = new THREE.Group();
  const float = mesh(new THREE.CylinderGeometry(.45, .54, .25, 12), '#ed7753');
  const pole = mesh(new THREE.CylinderGeometry(.054, .06, .91, 8), '#f6e7aa', [0, .42, 0]);
  const flag = box(.4, .27, .05, '#fae07d', .18, .85, 0);
  marker.position.set(px(x), .13, pz(z));
  marker.add(float, pole, flag);
  view.scene.add(marker);
  return {marker, float, index: i};
});
view.scene.add(box(1.35, .28, 1.48, '#e0ba78', px(dock[0]), .16, pz(dock[1])));
for (const dx of [-.56, .56]) for (const dz of [-.61, .61]) {
  view.scene.add(box(.13, .52, .13, '#775d4a', px(dock[0]) + dx, .29, pz(dock[1]) + dz));
}
const skiff = new THREE.Group();
const hull = mesh(new THREE.CapsuleGeometry(.42, .35, 4, 10), '#ef5a3b', [0, .15, 0]);
hull.rotation.x = Math.PI / 2;
hull.scale.set(1, 1.37, .48);
skiff.add(hull, box(.53, .21, .68, '#f9efc6', 0, .33, 0), box(.21, .19, .29, '#2a5a66', 0, .45, .23));
const livery = groundMark(surveyMark, .8, .455);
livery.position.z = -.17;
skiff.add(livery);
view.scene.add(skiff);
let target = launch;
let heading = 'east';
skiff.position.set(px(launch[0]), 0, pz(launch[1]));
view.animate(now => {
  skiff.position.x += (px(target[0]) - skiff.position.x) * tuning.steering;
  skiff.position.z += (pz(target[1]) - skiff.position.z) * tuning.steering;
  skiff.position.y = .03 + Math.sin(now / 260) * .024;
  skiff.rotation.y = turns[heading];
  marks.forEach(({marker, index}) => { marker.position.y = .13 + Math.sin(now / 300 + index) * .05; });
});
view.canvas.setAttribute('aria-label', '3D 水道、礁石、浮标和驾驶的测量船');

mount({
  production,
  create: () => ({at: launch, heading: 'east', used: 0, found: [], notice: ''}),
  keys: {ArrowLeft: 'west', ArrowUp: 'north', ArrowDown: 'south', ArrowRight: 'east'},
  step(s, id) {
    if (!Object.hasOwn(directions, id)) return s;
    const [dx, dz] = directions[id];
    const [x, z] = s.at;
    const at = [x + dx, z + dz];
    if (at[0] < 0 || at[0] >= columns || at[1] < 0 || at[1] >= rows || reefs.some(reef => same(reef, at))) {
      const used = s.used + tuning.grounding_cost;
      if (used === s.used && s.notice === '前方水道不通') return s;
      return {...s, used, notice: '前方水道不通', phase: fuel({used}) ? 'playing' : 'lost'};
    }
    const touched = beacons.findIndex(beacon => same(beacon, at));
    const found = touched >= 0 && !s.found.includes(touched) ? [...s.found, touched] : s.found;
    const used = s.used + tuning.sailing_cost;
    const back = same(at, dock);
    return {at, used, found, heading: id, notice: back && found.length < beacons.length ? '浮标未测齐' : '',
      phase: back && found.length === beacons.length ? 'won' : !fuel({used}) ? 'lost' : 'playing'};
  },
  hud: s => [['浮标', s.found.length + ' / 3'], ['燃料', fuel(s)], ['泊位', (s.at[0] + 1) + '·' + (s.at[1] + 1)]],
  draw(s) {
    target = s.at;
    heading = s.heading;
    for (const {float, index} of marks) float.material.color.set(s.found.includes(index) ? '#9be49b' : '#ed7753');
    return view.canvas;
  },
  controls: () => [
    action('west', '←', {name: '向西航行'}), action('north', '↑', {name: '向北航行'}),
    action('south', '↓', {name: '向南航行'}), action('east', '→', {name: '向东航行'}),
  ],
  status: (s, mode) => ({menu: '测过三个浮标，然后靠右上方的木码头。', won: '浮标测完，船已返港。', lost: '燃料用尽。'})[mode]
    ?? (s.notice || '蓝湾航线'),
  inspect: s => ({x: s.at[0], z: s.at[1], found: s.found.length, fuel: fuel(s), docked: same(s.at, dock)}),
});
