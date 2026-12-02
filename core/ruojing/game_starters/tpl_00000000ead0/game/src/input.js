// 键鼠与触屏汇成同一份输入：方向、视角增量、是否按住施法，以及一次性动作。
import { bindMovementKeyboard } from '../vendor/ruojing-movement.js';

const ACTION_KEYS = { Space: 'jump', KeyE: 'interact', KeyR: 'reset', KeyP: 'pause', Escape: 'pause', KeyM: 'mute', KeyH: 'hints',
  Digit1: 'spell:0', Digit2: 'spell:1', Digit3: 'spell:2', Digit4: 'spell:3' };
const HELD_KEYS = ['ShiftLeft', 'ShiftRight', 'KeyQ', 'KeyC', 'KeyF'];

export function createInput({ canvas, touch, active, onAction, onSuspend, onDevice, initialDevice = 'keyboard' }) {
  const held = new Set();
  const look = { x: 0, y: 0 };
  const stick = { id: null, x: 0, y: 0, ox: 0, oy: 0, moved: false };
  const drag = { id: null, x: 0, y: 0, moved: false };
  let mouseCast = false, touchCast = false, castPressed = false, mouseOrbit = false, target = null, device = initialDevice;
  const useDevice = kind => { if (device !== kind) { device = kind; target = null; onDevice?.(kind); } };
  function pointTo(event) {
    const rect = canvas.getBoundingClientRect();
    target = { x: 2 * (event.clientX - rect.left) / rect.width - 1, y: 1 - 2 * (event.clientY - rect.top) / rect.height,
      touch: device === 'touch' };
  }
  const release = () => {
    held.clear(); mouseCast = touchCast = castPressed = mouseOrbit = false; look.x = look.y = 0;
    target = null;
    stick.id = drag.id = null; stick.x = stick.y = 0;
    touch.stick.classList.remove('on');
    touch.knob.style.transform = '';
    touch.cast.classList.remove('down');
  };
  const keyboard = bindMovementKeyboard({ onPress: () => useDevice('keyboard'), onSuspend: () => { release(); onSuspend?.(); } });

  addEventListener('keydown', event => {
    if (event.ctrlKey || event.altKey || event.metaKey || event.target?.closest?.('input, textarea, select')) return;
    if (HELD_KEYS.includes(event.code)) {
      if (active()) {
        held.add(event.code);
        if (event.code === 'KeyF' && !event.repeat) castPressed = true;
        event.preventDefault();
      }
      useDevice('keyboard');
      return;
    }
    const action = ACTION_KEYS[event.code];
    if (!action || event.repeat) return;
    if (event.code === 'Space' && !active() && event.target?.closest?.('button')) return;
    if (active() || action === 'pause' || action === 'mute') { if (event.code === 'Space') event.preventDefault(); onAction(action); }
  });
  addEventListener('keyup', event => held.delete(event.code));

  canvas.addEventListener('contextmenu', event => event.preventDefault());
  canvas.addEventListener('mousedown', event => {
    if (!active()) return;
    useDevice('keyboard');
    if (event.button === 0) {
      pointTo(event);
      mouseCast = castPressed = true;
    } else if (event.button === 2) {
      mouseOrbit = true;
      target = null;
    }
  });
  addEventListener('mouseup', event => {
    if (event.button === 0) mouseCast = false;
    if (event.button === 2) mouseOrbit = false;
  });
  addEventListener('mousemove', event => {
    if (!active() || device !== 'keyboard') return;
    if (mouseOrbit && (event.buttons & 2)) {
      look.x += event.movementX;
      look.y += event.movementY;
    } else if (event.target === canvas) {
      pointTo(event);
    }
  });
  canvas.addEventListener('wheel', event => {
    if (!active()) return;
    event.preventDefault();
    onAction(event.deltaY > 0 ? 'next' : 'prev');
  }, { passive: false });
  // 左侧摇杆和右侧点地、拖动可同时使用。
  const capture = (element, event) => { try { element.setPointerCapture(event.pointerId); } catch { /* 忽略 */ } };
  touch.stickZone.addEventListener('pointerdown', event => {
    if (stick.id !== null || !active()) return;
    useDevice('touch');
    Object.assign(stick, { id: event.pointerId, ox: event.clientX, oy: event.clientY, x: 0, y: 0, moved: false });
    touch.stick.style.left = event.clientX + 'px'; touch.stick.style.top = event.clientY + 'px';
    touch.stick.classList.add('on');
    capture(touch.stickZone, event);
  });
  touch.stickZone.addEventListener('pointermove', event => {
    if (event.pointerId !== stick.id) return;
    const dx = event.clientX - stick.ox, dy = event.clientY - stick.oy, length = Math.hypot(dx, dy), reach = 52;
    if (length < 7 && !stick.moved) return;
    stick.moved = true;
    const scale = length > reach ? reach / length : 1;
    stick.x = dx * scale / reach; stick.y = dy * scale / reach;
    touch.knob.style.transform = `translate(${dx * scale}px, ${dy * scale}px)`;
  });
  touch.lookZone.addEventListener('pointerdown', event => {
    if (drag.id !== null || !active()) return;
    useDevice('touch');
    Object.assign(drag, { id: event.pointerId, x: event.clientX, y: event.clientY, moved: false });
    capture(touch.lookZone, event);
  });
  touch.lookZone.addEventListener('pointermove', event => {
    if (event.pointerId !== drag.id) return;
    const dx = event.clientX - drag.x, dy = event.clientY - drag.y;
    if (!drag.moved && Math.hypot(dx, dy) < 7) return;
    drag.moved = true;
    target = null;
    look.x += dx * 1.8;
    look.y += dy * 1.8;
    drag.x = event.clientX; drag.y = event.clientY;
  });
  for (const type of ['pointerup', 'pointercancel', 'lostpointercapture']) {
    touch.stickZone.addEventListener(type, event => {
      if (event.pointerId !== stick.id) return;
      if (type === 'pointerup' && !stick.moved && active()) pointTo(event);
      stick.id = null; stick.x = stick.y = 0;
      touch.knob.style.transform = '';
      touch.stick.classList.remove('on');
    });
    touch.lookZone.addEventListener(type, event => {
      if (event.pointerId !== drag.id) return;
      if (type === 'pointerup' && !drag.moved && active()) pointTo(event);
      drag.id = null;
    });
    touch.cast.addEventListener(type, () => { touchCast = false; touch.cast.classList.remove('down'); });
  }
  touch.cast.addEventListener('pointerdown', event => {
    if (!active()) return;
    useDevice('touch');
    touchCast = castPressed = true;
    touch.cast.classList.add('down');
    capture(touch.cast, event);
  });
  touch.jump.addEventListener('pointerdown', () => { if (active()) { useDevice('touch'); onAction('jump'); } });
  touch.next.addEventListener('pointerdown', () => { if (active()) { useDevice('touch'); onAction('next'); } });

  return {
    // 每帧读取一次；视角增量读后清零。
    sample() {
      const usingStick = stick.id !== null;
      const frame = {
        moveX: usingStick ? stick.x : keyboard.x, moveY: usingStick ? stick.y : keyboard.y,
        lookX: look.x, lookY: look.y, target,
        turn: (held.has('KeyC') ? 1 : 0) - (held.has('KeyQ') ? 1 : 0),
        sprint: held.has('ShiftLeft') || held.has('ShiftRight') || (usingStick && Math.hypot(stick.x, stick.y) > 0.92),
        cast: mouseCast || touchCast || held.has('KeyF') || castPressed,
      };
      look.x = look.y = 0;
      castPressed = false;
      return frame;
    },
    release() { release(); keyboard.clear(); },
  };
}
