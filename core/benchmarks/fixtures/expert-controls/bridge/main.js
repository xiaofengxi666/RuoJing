const canvas = document.querySelector('#bridge');
const brush = canvas.getContext('2d');
const status = document.querySelector('#status');
window.__ruojingReady = false;
const {reach, gap} = await (await fetch('./bridge.json')).json();
const flightTime = 0.6;
const gravity = 20;
const horizontalSpeed = reach / flightTime;
const nearEdge = 80;
const pixelsPerMetre = 88;
const deck = 100;
let phase, x, y, verticalSpeed, crossingX;

function reset() {
  phase = '近岸';
  x = y = verticalSpeed = 0;
  crossingX = null;
}

function draw() {
  brush.clearRect(0, 0, canvas.width, canvas.height);
  brush.fillStyle = '#49656c';
  brush.fillRect(0, deck, nearEdge, canvas.height - deck);
  const farEdge = nearEdge + gap * pixelsPerMetre;
  brush.fillRect(farEdge, deck, canvas.width - farEdge, canvas.height - deck);
  brush.fillStyle = '#ad491c';
  brush.fillRect(nearEdge + x * pixelsPerMetre - 5, deck - y * pixelsPerMetre - 14, 10, 14);
  status.textContent = '位置：' + phase;
}

function step(dt) {
  if (phase !== '空中') return;
  const previousY = y;
  x += horizontalSpeed * dt;
  y += verticalSpeed * dt - gravity * dt * dt / 2;
  verticalSpeed -= gravity * dt;
  // The feet can meet the far deck only on the descending crossing of its height.
  if (previousY >= 0 && y <= 0.000001 && verticalSpeed < 0) {
    crossingX = Number(x.toFixed(2));
    if (x >= gap) {
      phase = '对岸';
      y = 0;
    }
  }
  if (y < -1.2) phase = '跌落';
}

document.addEventListener('keydown', event => {
  if (event.repeat) return;
  if (event.code === 'KeyR') reset();
  if (phase === '近岸' && ['Space', 'ArrowRight'].includes(event.code)) {
    event.preventDefault();
    phase = '空中';
    verticalSpeed = event.code === 'Space' ? gravity * flightTime / 2 : 0;
  }
  draw();
});

reset();
draw();
let previous = performance.now();
let accumulated = 0;
function frame(time) {
  accumulated += Math.max(0, time - previous) / 1000;
  previous = time;
  while (accumulated >= 1 / 120) {
    step(1 / 120);
    accumulated -= 1 / 120;
  }
  draw();
  requestAnimationFrame(frame);
}
requestAnimationFrame(frame);
window.__ruojingInspect = () => ({phase, x: Number(x.toFixed(2)), y: Number(y.toFixed(2)), crossingX});
window.__ruojingReady = true;
