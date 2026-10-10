// 新项目 2026/10/10 15:32:04 — Canvas 2D 小游戏入口。
const canvas = document.getElementById('game');
const ctx = canvas.getContext('2d');
const keys = new Set();
addEventListener('keydown', (e) => keys.add(e.code));
addEventListener('keyup', (e) => keys.delete(e.code));

function resize() {
  canvas.width = innerWidth * devicePixelRatio;
  canvas.height = innerHeight * devicePixelRatio;
  ctx.setTransform(devicePixelRatio, 0, 0, devicePixelRatio, 0, 0);
}
addEventListener('resize', resize);
resize();

const player = { x: innerWidth / 2, y: innerHeight / 2, speed: 260 };
let last = performance.now();

function frame(now) {
  const dt = Math.min((now - last) / 1000, 0.05);
  last = now;
  if (keys.has('ArrowLeft') || keys.has('KeyA')) player.x -= player.speed * dt;
  if (keys.has('ArrowRight') || keys.has('KeyD')) player.x += player.speed * dt;
  if (keys.has('ArrowUp') || keys.has('KeyW')) player.y -= player.speed * dt;
  if (keys.has('ArrowDown') || keys.has('KeyS')) player.y += player.speed * dt;
  ctx.fillStyle = '#10131a';
  ctx.fillRect(0, 0, innerWidth, innerHeight);
  ctx.fillStyle = '#5ad1ff';
  ctx.beginPath();
  ctx.arc(player.x, player.y, 18, 0, Math.PI * 2);
  ctx.fill();
  ctx.fillStyle = '#e6e9ef';
  ctx.font = '20px sans-serif';
  ctx.fillText('新项目 2026/10/10 15:32:04', 24, 36);
  requestAnimationFrame(frame);
}
requestAnimationFrame(frame);
