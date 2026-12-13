const canvas = tt.createCanvas();
const ctx = canvas.getContext('2d');

const targets = [
  [0.3, 0.52],
  [0.7, 0.44],
  [0.5, 0.64],
];

let hits = 0;
let width = 375;
let height = 667;
let radius = 36;
let hudTop = 72;
let paused = false;

function measureLayout() {
  const info = tt.getSystemInfoSync();
  const ratio = info.pixelRatio || 1;
  width = info.windowWidth;
  height = info.windowHeight;
  radius = Math.max(28, Math.min(44, Math.min(width, height) * 0.11));

  const safeTop = info.safeArea ? info.safeArea.top : (info.statusBarHeight || 20);
  let capsuleBottom = safeTop + 44;
  if (typeof tt.getMenuButtonBoundingClientRect === 'function') {
    try {
      const rect = tt.getMenuButtonBoundingClientRect();
      if (rect && rect.bottom) capsuleBottom = Math.max(capsuleBottom, rect.bottom);
    } catch (_) {}
  }
  hudTop = capsuleBottom + 28;

  canvas.width = Math.round(width * ratio);
  canvas.height = Math.round(height * ratio);
  ctx.setTransform(canvas.width / width, 0, 0, canvas.height / height, 0, 0);
}

function currentTarget() {
  const finished = hits === targets.length;
  const [rx, ry] = finished ? [0.5, 0.56] : targets[hits];
  return { x: width * rx, y: Math.max(hudTop + radius + 32, height * ry) };
}

function draw() {
  if (paused) return;
  const finished = hits === targets.length;
  const { x, y } = currentTarget();

  ctx.fillStyle = '#14202e';
  ctx.fillRect(0, 0, width, height);

  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.fillStyle = '#ffffff';
  ctx.font = '22px sans-serif';
  ctx.fillText(finished ? '本局完成' : '依次点亮目标', width / 2, hudTop);

  ctx.font = '16px sans-serif';
  ctx.fillStyle = '#a8c0d8';
  ctx.fillText(`${hits} / ${targets.length}`, width / 2, hudTop + 30);

  ctx.fillStyle = finished ? '#ffcd63' : '#7ee0b3';
  ctx.beginPath();
  ctx.arc(x, y, radius, 0, Math.PI * 2);
  ctx.fill();

  ctx.fillStyle = '#14202e';
  ctx.font = '18px sans-serif';
  ctx.fillText(finished ? '重玩' : String(hits + 1), x, y);
}

tt.onTouchStart((event) => {
  if (paused || !event.changedTouches || event.changedTouches.length !== 1) return;
  const touch = event.changedTouches[0];
  const { x, y } = currentTarget();
  if (Math.hypot(touch.clientX - x, touch.clientY - y) > radius) return;
  hits = hits === targets.length ? 0 : hits + 1;
  draw();
});

tt.onHide(() => {
  paused = true;
});

tt.onShow(() => {
  paused = false;
  measureLayout();
  draw();
});

if (typeof tt.onWindowResize === 'function') {
  tt.onWindowResize(() => {
    measureLayout();
    draw();
  });
}

measureLayout();
draw();
