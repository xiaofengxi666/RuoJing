import assert from 'node:assert/strict';
import { pathToFileURL } from 'node:url';
import { resolve } from 'node:path';

const win = new EventTarget();
const doc = new EventTarget();
const canvas = new EventTarget();
let position;
let frame;
let now = performance.now();
const context = {
  setTransform() {}, fillRect() {}, beginPath() {}, fill() {}, fillText() {},
  arc(x, y) { position = [x, y]; },
};
canvas.getContext = () => context;
doc.getElementById = () => canvas;
Object.assign(globalThis, { window: win, document: doc, innerWidth: 640, innerHeight: 480,
  devicePixelRatio: 1, addEventListener: win.addEventListener.bind(win), requestAnimationFrame(next) { frame = next; } });
await import(pathToFileURL(resolve(process.argv[2], 'src/main.js')));

function draw() { frame(now += 16); return position; }
function key(type, code, flags = {}) {
  const event = Object.assign(new Event(type, { cancelable: true }), { code, ...flags });
  win.dispatchEvent(event);
  return event.defaultPrevented;
}
const down = (code, flags) => key('keydown', code, flags);
const up = (code, flags) => key('keyup', code, flags);
const start = draw();
assert.ok(down('KeyW'));
down('ShiftLeft', { key: 'Shift', shiftKey: true });
down('KeyD', { shiftKey: true });
const diagonal = draw();
assert.ok(diagonal[0] > start[0] && diagonal[1] < start[1]);
up('KeyD');
assert.ok(draw()[1] < diagonal[1]);
up('KeyW');
down('KeyA');
down('ArrowLeft');
up('KeyA');
const left = draw();
assert.ok(left[0] < diagonal[0]);
down('KeyD');
down('ArrowLeft', { repeat: true });
const right = draw();
assert.ok(right[0] > left[0]);
up('KeyD');
assert.deepEqual(draw(), right);

for (const interrupt of [
  () => win.dispatchEvent(new Event('blur')),
  () => win.dispatchEvent(new Event('pagehide')),
  () => win.dispatchEvent(new Event('focus')),
  () => { doc.hidden = true; doc.dispatchEvent(new Event('visibilitychange')); doc.hidden = false; },
  () => { assert.equal(down('KeyA', { ctrlKey: true }), false); },
  () => { up('AltLeft', { key: 'Alt' }); },
  () => { doc.dispatchEvent(new Event('compositionstart')); },
  () => { assert.equal(down('KeyD', { isComposing: true }), false); },
  () => { assert.equal(down('KeyD', { keyCode: 229 }), false); },
]) {
  down('KeyD');
  const moving = draw();
  interrupt();
  down('KeyD', { repeat: true });
  assert.deepEqual(draw(), moving);
  down('KeyD');
  assert.ok(draw()[0] > moving[0]);
  up('KeyD');
}
