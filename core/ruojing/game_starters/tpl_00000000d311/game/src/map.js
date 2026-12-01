import { choicesAt, mudWindow, pathPoint, places, trails } from './logic.js';

const width = 1100;
const height = 700;
const arrows = { up: '↑', down: '↓', left: '←', right: '→' };
const tau = 2 * Math.PI;

function polygon(ctx, points, color) {
  ctx.beginPath();
  ctx.moveTo(...points[0]);
  for (const point of points.slice(1)) ctx.lineTo(...point);
  ctx.closePath();
  ctx.fillStyle = color;
  ctx.fill();
}

function ellipse(ctx, x, y, rx, ry, color, angle = 0) {
  ctx.beginPath();
  ctx.ellipse(x, y, rx, ry, angle, 0, tau);
  ctx.fillStyle = color;
  ctx.fill();
}

function stroke(ctx, points, color, size) {
  ctx.beginPath();
  ctx.moveTo(...points[0]);
  for (const point of points.slice(1)) ctx.lineTo(...point);
  ctx.lineCap = 'round';
  ctx.lineJoin = 'round';
  ctx.lineWidth = size;
  ctx.strokeStyle = color;
  ctx.stroke();
}

function text(ctx, value, x, y, color, size = 22) {
  ctx.font = `700 ${size}px "Microsoft YaHei UI", "PingFang SC", sans-serif`;
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.fillStyle = color;
  ctx.fillText(value, x, y);
}

function cabin(ctx, x, y, roof, scale) {
  ctx.save();
  ctx.translate(x, y);
  ctx.scale(scale, scale);
  ellipse(ctx, 14, 9, 42, 15, '#18252362', .10);
  polygon(ctx, [[-34, -23], [22, -18], [24, 12], [-33, 12]], '#e4c793');
  polygon(ctx, [[22, -18], [45, -31], [45, 1], [24, 12]], '#a78459');
  polygon(ctx, [[-43, -22], [-21, -52], [31, -49], [20, -16]], roof);
  polygon(ctx, [[20, -16], [31, -49], [49, -27], [45, -20]], '#574539');
  stroke(ctx, [[-21, -51], [31, -48]], '#f4dba393', 2);
  for (let row = 0; row < 3; row++) stroke(ctx, [[-31 - 4 * row, -38 + 5 * row], [23 - row, -34 + 5 * row]], '#2d2c322b', 1.8);
  ctx.fillStyle = '#6b4d38';
  ctx.fillRect(-5, -7, 10, 19);
  for (const [x, y] of [[-26, -13], [11, -11], [33, -12]]) {
    ctx.fillStyle = '#654839';
    ctx.fillRect(x, y, 10, 10);
    ctx.fillStyle = '#ffe8a2';
    ctx.fillRect(x + 2, y + 2, 6, 6);
  }
  ctx.restore();
}

function pine(ctx, x, y, scale, lit) {
  ctx.save();
  ctx.translate(x, y);
  ctx.scale(scale, scale);
  ellipse(ctx, 13, 6, 39, 11, '#172d2e46', .16);
  stroke(ctx, [[0, -24], [0, 5]], '#523e31', 5);
  for (const level of [0, 13, 28]) {
    polygon(ctx, [[-26 + level / 4, -8 - level], [-7, -26 - level], [0, -52 - level],
      [10, -25 - level], [29 - level / 4, -10 - level], [2, -4 - level]], lit ? '#34483a' : '#1d3938');
    polygon(ctx, [[-26 + level / 4, -8 - level], [-7, -26 - level], [0, -52 - level],
      [1, -18 - level], [10, -12 - level], [2, -4 - level]], lit ? '#627357' : '#3a5a4d');
  }
  ctx.restore();
}

function waterX(y) {
  return 420 + 63 * Math.sin((y + 70) / 157) + (y - 270) * .065;
}

const trailPoints = trails.map(trail => Array.from({ length: 81 }, (_, index) => {
  const { x, y } = pathPoint(trail, index / 80);
  return [x, y];
}));

function landscape(ctx) {
  let seed = 98131;
  const random = () => {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
    return seed / 4294967296;
  };
  const daylight = ctx.createLinearGradient(80, 720, 1080, 0);
  daylight.addColorStop(0, '#6b6440');
  daylight.addColorStop(.38, '#8b8a55');
  daylight.addColorStop(.76, '#b39a61');
  daylight.addColorStop(1, '#e1bb77');
  ctx.fillStyle = daylight;
  ctx.fillRect(0, 0, width, height);

  polygon(ctx, [[0, 0], [478, 0], [387, 39], [335, 26], [265, 108], [211, 82], [159, 163], [0, 205]], '#465d51');
  polygon(ctx, [[0, 0], [314, 0], [270, 32], [186, 77], [218, 0], [159, 163], [146, 101], [0, 171]], '#587067');
  polygon(ctx, [[0, 0], [109, 0], [86, 49], [22, 93], [0, 94]], '#b8bda2');
  polygon(ctx, [[227, 0], [413, 0], [365, 28], [328, 24], [265, 81], [280, 42], [227, 55]], '#a5ae92');
  polygon(ctx, [[877, 0], [1100, 0], [1100, 214], [1020, 190], [970, 104], [911, 61], [824, 67]], '#ad8957');
  polygon(ctx, [[940, 0], [1100, 0], [1100, 163], [1036, 129], [1012, 71], [973, 43], [950, 66]], '#e5be79');
  ellipse(ctx, 739, 460, 255, 127, '#a3995f80', -.39);
  ellipse(ctx, 134, 650, 250, 91, '#b18c5477', -.11);
  ellipse(ctx, 952, 642, 203, 84, '#535f4480', -.37);
  for (let index = 0; index < 2900; index++) {
    const x = random() * width;
    const y = random() * height;
    const paint = random() < .54 ? '#f2d49128' : '#283d3131';
    ellipse(ctx, x, y, 1.4 + random() * 5, .7 + random() * 2.1, paint, -.28);
  }

  const river = Array.from({ length: 39 }, (_, index) => {
    const y = (index - 1) * 20;
    return [waterX(y), y];
  });
  stroke(ctx, river, '#4d593d84', 104);
  stroke(ctx, river, '#b6a678', 91);
  const water = ctx.createLinearGradient(410, 0, 460, height);
  water.addColorStop(0, '#8ca9a1');
  water.addColorStop(.56, '#527f81');
  water.addColorStop(1, '#356466');
  stroke(ctx, river, water, 76);
  for (let index = 0; index < 82; index++) {
    const y = random() * height;
    const x = waterX(y) + (random() - .5) * 55;
    stroke(ctx, [[x, y], [x + 4 + random() * 16, y + 7 + random() * 6]], '#c7d7b653', 1.4);
  }

  for (let index = 0; index < 97; index++) {
    const x = random() * width;
    const y = 73 + random() * 627;
    if (Math.abs(x - waterX(y)) < 66 || trailPoints.some(path => path.some(([px, py]) => Math.hypot(px - x, py - y) < 43))) continue;
    if (x < 108 || x > 981 || y < 124 || y > 633 || random() > .49) pine(ctx, x, y, .45 + random() * .72, x > 560);
    else ellipse(ctx, x, y, 5 + random() * 16, 3 + random() * 6, '#6a6b487a', -.2);
  }
}

function roadwork(ctx) {
  for (const [index, trail] of trails.entries()) {
    const points = trailPoints[index];
    stroke(ctx, points.map(([x, y]) => [x + 4, y + 7]), '#26382d5f', trail.shortcut ? 28 : 37);
    stroke(ctx, points, trail.shortcut ? '#595a3e' : '#87734f', trail.shortcut ? 25 : 35);
    stroke(ctx, points, trail.shortcut ? '#887d50' : '#cfb782', trail.shortcut ? 18 : 28);
    stroke(ctx, points, trail.shortcut ? '#9c8958' : '#e4cb91', trail.shortcut ? 10 : 19);
    for (let step = 1; step < points.length - 1; step += 2) {
      const [x, y] = points[step];
      if (Math.abs(x - waterX(y)) < 37) {
        const angle = Math.atan2(y - points[step - 1][1], x - points[step - 1][0]) + Math.PI / 2;
        const dx = Math.cos(angle) * 16;
        const dy = Math.sin(angle) * 16;
        stroke(ctx, [[x - dx, y - dy], [x + dx, y + dy]], step % 3 ? '#9b7044' : '#c4985b', 5.2);
      }
    }
    if (trail.shortcut) {
      for (const a of [mudWindow[0], 1 - mudWindow[0]]) {
        const dot = pathPoint(trail, a);
        ellipse(ctx, dot.x, dot.y, 9, 9, '#785d3f');
        ellipse(ctx, dot.x, dot.y - 2, 6, 5, '#ffd06d');
      }
      const mud = pathPoint(trail, .56);
      for (let dot = 0; dot < 8; dot++) ellipse(ctx, mud.x - 21 + 5 * dot, mud.y - 15 + dot * 3, 9, 5, '#62422f95', .4);
    }
  }
}

function label(ctx, value, x, y, kind) {
  const palette = {
    mail: ['#ffd584', '#33281c'],
    sent: ['#d0dcb0', '#2a4635'],
    land: ['#3c4a41', '#f4dec0'],
  };
  const [background, ink] = palette[kind];
  const size = kind === 'land' ? 19 : 24;
  ctx.font = `700 ${size}px "Microsoft YaHei UI", "PingFang SC", sans-serif`;
  const box = Math.ceil(ctx.measureText(value).width) + 26;
  ctx.beginPath();
  ctx.roundRect(x - box / 2, y - 16, box, 33, 6);
  ctx.fillStyle = '#26382b55';
  ctx.fill();
  ctx.beginPath();
  ctx.roundRect(x - box / 2, y - 18, box, 32, 6);
  ctx.fillStyle = background;
  ctx.fill();
  text(ctx, value, x, y - 2, ink, size);
}

function rider(ctx, x, y, angle, fast) {
  ellipse(ctx, x + 5, y + 6, 22, 15, '#23322e70', .2);
  ctx.save();
  ctx.translate(x, y);
  ctx.rotate(angle);
  if (fast) stroke(ctx, [[-34, 0], [-13, 0]], '#fff0afcf', 3);
  for (const wheel of [-17, 16]) {
    stroke(ctx, [[wheel - 6, 0], [wheel + 6, 0]], '#172322', 7);
    stroke(ctx, [[wheel - 4, 0], [wheel + 4, 0]], '#b3b0a0', 2);
  }
  stroke(ctx, [[-16, 0], [12, 0]], '#415f58', 7);
  ellipse(ctx, -5, 0, 11, 10, '#a94c30');
  ellipse(ctx, 4, -1, 9, 9, '#3e685c');
  ellipse(ctx, 8, -2, 6, 6, '#f7ce83');
  stroke(ctx, [[11, -7], [11, 7]], '#183f37', 3.5);
  ellipse(ctx, -7, -2, 4, 5, '#f3d889');
  ctx.restore();
}

export function mapRenderer(canvas) {
  const ctx = canvas.getContext('2d');
  const terrain = document.createElement('canvas');
  terrain.width = width;
  terrain.height = height;
  const ground = terrain.getContext('2d');
  landscape(ground);
  roadwork(ground);
  for (const [id, place] of Object.entries(places)) {
    if (place.roof) cabin(ground, place.x - 9, place.y - 25, place.roof, id === 'office' ? 1.15 : .88);
  }
  label(ground, '邮局', places.office.x, places.office.y + 34, 'land');
  label(ground, '石脊长坡', places.ridge.x + 7, places.ridge.y - 34, 'land');
  label(ground, '泥地近路', 410, 365, 'land');
  const vignette = ground.createRadialGradient(570, 355, 350, 520, 350, 682);
  vignette.addColorStop(0, '#24302c00');
  vignette.addColorStop(1, '#142e2c70');
  ground.fillStyle = vignette;
  ground.fillRect(0, 0, width, height);

  return (round, position, effects, time, reducedMotion) => {
    ctx.drawImage(terrain, 0, 0);
    const { x, y } = position;
    if (!reducedMotion) {
      for (let index = 0; index < 14; index++) {
        const waterY = (index * 105 + time * .033) % height;
        const waterPoint = waterX(waterY) + 22 * Math.sin(index * 9);
        stroke(ctx, [[waterPoint, waterY], [waterPoint + 7, waterY + 5]], '#d9eacc78', 1.7);
      }
    }
    if (round.ride) {
      const trail = trails[round.ride.trail];
      const remainder = round.ride.reverse
        ? trailPoints[round.ride.trail].slice(0, 81 - Math.floor(round.ride.progress * 80))
        : trailPoints[round.ride.trail].slice(Math.floor(round.ride.progress * 80));
      stroke(ctx, remainder, '#f9eac778', 6);
      if (trail.shortcut && !round.ride.missed) {
        const spot = pathPoint(trail, .53);
        ellipse(ctx, spot.x, spot.y, 20, 12, '#ffce6455', .4);
      }
    }
    for (const stop of round.activeStops) {
      const place = places[stop];
      const sent = round.delivered.includes(stop);
      ellipse(ctx, place.x, place.y, 15, 12, sent ? '#335c43ac' : '#8f4f289f');
      ellipse(ctx, place.x, place.y - 2, 10, 8, sent ? '#d1e6b1' : '#ffdb8d');
      label(ctx, (sent ? '✓ ' : '') + place.name, place.x, place.y + 29, sent ? 'sent' : 'mail');
    }
    if (round.phase === 'playing' && !round.ride) {
      for (const [direction, exit] of Object.entries(choicesAt(round))) {
        const point = pathPoint(trails[exit.trail], exit.reverse ? .86 : .14);
        ellipse(ctx, point.x, point.y, 16, 16, trails[exit.trail].shortcut ? '#854a2cea' : '#2a483be5');
        text(ctx, arrows[direction], point.x, point.y - 1, '#ffefc4', 23);
      }
    }
    if (!reducedMotion && round.ride && round.tick < round.boostedUntil) {
      for (let index = 0; index < 5; index++) {
        const distance = 21 + (index * 11 + time * .13) % 47;
        const dx = Math.cos(round.heading) * distance;
        const dy = Math.sin(round.heading) * distance;
        ellipse(ctx, x - dx, y - dy + (index % 3 - 1) * 7, 3.2, 2.2, '#fff1b79d', round.heading);
      }
    }
    rider(ctx, x, y, round.heading, round.tick < round.boostedUntil);
    for (const effect of effects) {
      const age = (time - effect.since) / 780;
      if (age >= 1) continue;
      const ink = effect.type === 'skid' ? '#ffb17e' : '#ffedab';
      ctx.globalAlpha = 1 - age ** 2;
      if (!reducedMotion) {
        for (let index = 0; index < 12; index++) {
          const angle = index / 12 * tau;
          const radius = 13 + age * (30 + index % 4 * 7);
          ellipse(ctx, effect.x + Math.cos(angle) * radius, effect.y + Math.sin(angle) * radius, 3, 2, ink, angle);
        }
      }
      const labelText = { delivery: '送达', clean: '穿过泥地', skid: '打滑' }[effect.type];
      const labelY = effect.y - 39 - (reducedMotion ? 0 : age * 18);
      text(ctx, labelText, effect.x + 1, labelY + 2, '#253326', 25);
      text(ctx, labelText, effect.x, labelY, ink, 25);
      ctx.globalAlpha = 1;
    }
  };
}
