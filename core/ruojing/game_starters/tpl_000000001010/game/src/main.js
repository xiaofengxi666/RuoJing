import {action, loadStarter, mount} from '../vendor/ruojing-starters/game.js';
import {box, groundMark, mesh, THREE, world} from '../vendor/ruojing-starters/scene.js';

const {tuning, production, image: compass} = await loadStarter({
  art: 'assets/survey-compass.svg', notes: [165, 247, 330, 392, 147, 220, 294, 330],
  effect: (id, next) => next.missed ? 165 : id === 'scan' ? 523 : 330,
});

const bearings = ['南', '西南', '西', '西北', '北', '东北', '东', '东南'];
const markers = [
  {name: '甲 · 松台', heading: 2, reach: 1, color: '#e9a749'},
  {name: '乙 · 碧峡', heading: 5, reach: 0, color: '#4ab6aa'},
  {name: '丙 · 雪脊', heading: 7, reach: 1, color: '#bf8dd1'},
];
const view = world({background: '#ddeae5', ground: '#5d6d65', position: [7.4, 12, 16], fog: [31, 63]});
const plinth = mesh(new THREE.CylinderGeometry(8.3, 8.9, .4, 10), '#a7be9c', [0, -.2, 0]);
view.scene.add(plinth, groundMark(compass, 6.7, .016));
const base = mesh(new THREE.CylinderGeometry(1.75, 2.39, .5, 8), '#657d70', [0, .26, 0]);
view.scene.add(base, mesh(new THREE.CylinderGeometry(.31, .54, 1.3, 8), '#f6e4aa', [0, .99, 0]));
for (let h = 0; h < bearings.length; h++) {
  const angle = h * Math.PI / 4;
  const bar = box(.08, .03, 4.7, h % 2 ? '#859c87' : '#ecdf9a', -Math.sin(angle) * 4.35, .024, Math.cos(angle) * 4.35);
  bar.rotation.y = -angle;
  view.scene.add(bar);
}
const sites = markers.map(({heading, reach, color}) => {
  const angle = heading * Math.PI / 4;
  const distance = reach ? 6.9 : 4.3;
  const x = -Math.sin(angle) * distance;
  const z = Math.cos(angle) * distance;
  const stone = mesh(new THREE.DodecahedronGeometry(reach ? 1.22 : .73, 0), '#7d9488', [x, reach ? .72 : .48, z]);
  stone.scale.set(.9, 1.05, 1.05);
  const prism = mesh(new THREE.OctahedronGeometry(.44, 0), color, [x, reach ? 1.83 : 1.26, z]);
  view.scene.add(stone, prism);
  return prism;
});
for (let i = 0; i < 21; i++) {
  const angle = i * 2.39996;
  const r = 5.5 + (i % 4) * .66;
  if (markers.some(m => Math.abs(Math.sin((angle - m.heading * Math.PI / 4) / 2)) < .18)) continue;
  const x = Math.cos(angle) * r; const z = Math.sin(angle) * r;
  const height = .36 + .29 * (i % 6);
  view.scene.add(mesh(new THREE.ConeGeometry(.25 + height * .31, height, 5), i % 2 ? '#568675' : '#7ea48b', [x, height / 2, z]));
}
const sensor = new THREE.Group();
const scope = box(.44, .42, 1.7, '#284b58', 0, 0, .31);
const lens = mesh(new THREE.CylinderGeometry(.255, .19, .17, 14), '#56d4c3', [0, 0, 1.19]);
lens.rotation.x = Math.PI / 2;
sensor.add(scope, lens);
sensor.position.y = 1.75;
view.scene.add(sensor);
let yaw = 0;
let pitch = .09;
view.animate(now => {
  const distance = Math.atan2(Math.sin(yaw - sensor.rotation.y), Math.cos(yaw - sensor.rotation.y));
  sensor.rotation.y += distance * tuning.aim_response;
  sensor.rotation.x += (pitch - sensor.rotation.x) * tuning.aim_response;
  sites.forEach((site, i) => { site.rotation.y = now * .001 + i; });
});
view.canvas.setAttribute('aria-label', '3D 测绘台、观测仪和三处测绘碑');
const charge = s => Math.max(0, tuning.scanner_capacity - s.used);

mount({
  production,
  create: () => ({heading: 0, reach: 0, survey: 0, used: 0, missed: false}),
  keys: {ArrowLeft: 'turn-left', ArrowRight: 'turn-right', ArrowUp: 'focus', Enter: 'scan'},
  step(s, id) {
    if (id === 'turn-left' || id === 'turn-right') {
      return {...s, heading: (s.heading + (id === 'turn-right' ? 1 : 7)) % bearings.length, missed: false};
    }
    if (id === 'focus') return {...s, reach: 1 - s.reach, missed: false};
    if (id !== 'scan') return s;
    const marker = markers[s.survey];
    const offset = (marker.heading - s.heading + bearings.length) % bearings.length;
    const found = Math.min(offset, bearings.length - offset) <= tuning.aim_tolerance && marker.reach === s.reach;
    const survey = s.survey + Number(found);
    const used = s.used + (found ? 1 : tuning.miss_cost);
    return {...s, survey, used, missed: !found,
      phase: survey >= markers.length ? 'won' : !charge({used}) ? 'lost' : 'playing'};
  },
  hud: s => [['方位', bearings[s.heading]], ['焦距', s.reach ? '远' : '近'], ['剩余测次', charge(s)], ['已测', s.survey + ' / 3']],
  draw(s) {
    yaw = -s.heading * Math.PI / 4;
    pitch = s.reach ? -.04 : .14;
    sites.forEach((site, i) => { site.material.emissive.setHex(i === s.survey ? 0x575c33 : i < s.survey ? 0x287952 : 0); });
    return view.canvas;
  },
  controls: s => [
    action('turn-left', '↺', {name: '向左转动一档'}), action('turn-right', '↻', {name: '向右转动一档'}),
    action('focus', s.reach ? '切换近焦' : '切换远焦'),
    action('scan', '测绘', {className: 'primary'}),
  ],
  status: (s, mode) => {
    if (mode === 'won') return '三座测绘碑均已定位。';
    if (mode === 'lost') return '电量耗尽，测绘结束。';
    const {name, heading, reach} = markers[s.survey];
    return (s.missed ? '测点未对准。' : '') + '测绘目标 ' + name + ' · ' + bearings[heading] + ' · ' + (reach ? '远焦' : '近焦');
  },
  inspect: s => ({heading: s.heading, focus: s.reach, surveyed: s.survey, charge: charge(s), missed: s.missed}),
});
