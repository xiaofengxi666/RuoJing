import { CAMP, campClearing } from './camp.js';

export function createCampMap(canvas) {
  const size = canvas.width, half = size / 2, zoom = size / 49;
  const ctx = canvas.getContext('2d');
  const map = document.createElement('canvas');
  const scale = 3, extent = 126;
  map.width = map.height = extent * scale * 2;
  const land = map.getContext('2d');
  land.scale(scale, scale);
  land.translate(extent, extent);
  for (let z = -extent; z < extent; z += 2) for (let x = -extent; x < extent; x += 2) {
    const texture = Math.sin(x * 0.46 + z * 0.32) * Math.cos(z * 0.17) * 5;
    land.fillStyle = campClearing(x + 1, z + 1) > 0.51 ? `hsl(41 26% ${57 + texture / 3}%)` : `hsl(87 25% ${38 + texture}%)`;
    land.fillRect(x, z, 2, 2);
  }
  const footprint = ({ x, z, width, depth }, fill) => {
    land.fillStyle = fill;
    land.fillRect(x - width / 2, z - depth / 2, width, depth);
  };
  footprint({ x: CAMP.mill.x, z: CAMP.mill.z + 0.95, width: 5.4, depth: 5.2 }, '#8e6c46');
  function circle(context, x, y, radius, color) {
    context.fillStyle = color;
    context.beginPath();
    context.arc(x, y, radius, 0, Math.PI * 2);
    context.fill();
  }
  const basin = CAMP.basin;
  land.beginPath();
  land.ellipse(basin.x, basin.z, basin.rx, basin.rz, 0, 0, Math.PI * 2);
  land.fillStyle = '#4e8382';
  land.fill();
  for (const path of CAMP.paths) {
    land.beginPath();
    land.moveTo(...path[0]);
    for (const point of path.slice(1)) land.lineTo(...point);
    land.lineWidth = 1.5;
    land.strokeStyle = '#bcb79b';
    land.stroke();
  }
  const bridge = CAMP.bridge;
  land.save();
  land.translate(bridge.x, bridge.z);
  land.rotate(-bridge.angle);
  footprint({ x: 0, z: 0, width: bridge.length, depth: bridge.width }, '#ad8963');
  land.restore();
  footprint(CAMP.workshop, '#637d77');
  footprint(CAMP.lodge, '#637d77');
  for (const [x, z] of CAMP.trees) {
    circle(land, x + 0.2, z + 0.2, 2.5, '#4c633b');
    circle(land, x, z, 2.18, '#71834b');
  }
  circle(land, CAMP.mill.x, CAMP.mill.z, 2, '#a6b39d');
  circle(land, CAMP.rune.x, CAMP.rune.z, CAMP.rune.radius, '#a7ad9a');
  circle(land, CAMP.rune.x, CAMP.rune.z, CAMP.rune.radius * 0.77, '#879b94');
  for (const { x, z } of CAMP.targets) circle(land, x, z, 0.58, '#a2574d');

  let lastKey = '';
  return (player, lanterns, trailTarget) => {
    const { x, z } = player.position;
    const key = [Math.round(x * 5), Math.round(z * 5), Math.round(player.facing * 12), trailTarget?.x, trailTarget?.z,
      ...lanterns.map(lantern => lantern.lit)].join(',');
    if (key === lastKey) return;
    lastKey = key;
    const width = size / zoom * scale;
    ctx.drawImage(map, (x + extent) * scale - width / 2, (z + extent) * scale - width / 2, width, width, 0, 0, size, size);
    for (const lantern of lanterns) {
      let dx = (lantern.x - x) * zoom, dy = (lantern.z - z) * zoom;
      const distance = Math.hypot(dx, dy), rim = half - 19;
      if (distance > rim) {
        if (lantern.lit) continue;
        dx *= rim / distance;
        dy *= rim / distance;
      }
      const radius = distance > rim ? 4.5 : 7.8;
      ctx.save();
      ctx.translate(half + dx, half + dy);
      ctx.rotate(Math.PI / 4);
      ctx.fillStyle = lantern.lit ? '#ffd584' : '#b6e9ed';
      ctx.strokeStyle = '#24363b';
      ctx.lineWidth = 2.6;
      ctx.fillRect(-radius / 2, -radius / 2, radius, radius);
      ctx.strokeRect(-radius / 2, -radius / 2, radius, radius);
      ctx.restore();
    }
    if (trailTarget) {
      const dx = (trailTarget.x - x) * zoom, dy = (trailTarget.z - z) * zoom;
      const clamp = Math.min(1, (half - 12) / Math.max(1, Math.hypot(dx, dy)));
      ctx.save();
      ctx.translate(half + dx * clamp, half + dy * clamp);
      ctx.beginPath();
      for (let i = 0; i < 8; i++) {
        const angle = i * Math.PI / 4, radius = i % 2 ? 4 : 11;
        const px = Math.cos(angle) * radius, py = Math.sin(angle) * radius;
        if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
      }
      ctx.closePath();
      ctx.strokeStyle = '#483f26';
      ctx.lineWidth = 3;
      ctx.stroke();
      ctx.fillStyle = '#fff19b';
      ctx.fill();
      ctx.restore();
    }
    ctx.save();
    ctx.translate(half, half);
    ctx.rotate(Math.PI - player.facing);
    ctx.beginPath();
    ctx.moveTo(0, -16);
    ctx.lineTo(10, 11);
    ctx.lineTo(0, 6);
    ctx.lineTo(-10, 11);
    ctx.closePath();
    ctx.fillStyle = '#ffe1a1';
    ctx.strokeStyle = '#442e20';
    ctx.lineWidth = 3;
    ctx.lineJoin = 'round';
    ctx.stroke();
    ctx.fill();
    ctx.restore();
  };
}
