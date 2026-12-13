const track = (start, end, phase) => start + (end - start) * phase;
const sweep = phase => Math.max(0, Math.min(1, phase)) ** 2 * (3 - 2 * Math.max(0, Math.min(1, phase)));
let takeName, phase, seconds;
function orbit(target, distance, pitch, yaw, offset = 0) {
  const center = target.clone().add(new THREE.Vector3(Math.cos(yaw) * offset, 0, -Math.sin(yaw) * offset));
  camera.position.setFromSphericalCoords(distance, Math.PI / 2 - pitch, yaw).add(center);
  camera.lookAt(center);
  camera.updateMatrixWorld();
}
window.lens = () => {
  const subject = player.position.clone();
  subject.y += 1.04;
  if (takeName === 'fly') {
    const ease = 1 - (1 - phase) ** 1.8;
    const lookAt = subject.lerp(new THREE.Vector3(-.25, .65, -1.3), track(.95,.4,ease));
    orbit(lookAt, track(30, 10.5, ease), track(1, .315, ease), track(-.89, .12, phase), -.1);
    reticle.visible = false;
  }
  if (takeName === 'light') {
    subject.z -= 1.94;
    const angle = track(-.24, .29, phase);
    orbit(subject, 8.35 + 1.28 * Math.cos(phase * 2 * Math.PI), track(.24,.51,phase), angle, .1);
  }
  if (takeName === 'look' || takeName === 'red') {
    const original = takeName === 'look';
    const turn = original ? 0 : sweep((seconds - .27) / 2.25);
    const angle = original ? track(2.11, 3.39, sweep(phase)) : 3.39 + turn * 2.92;
    subject.y += .06;
    subject.z -= 1.7 * turn;
    orbit(subject, (original ? 5.5 - 1.92 * sweep(phase) : 3.58) + 5.5 * turn, .09 + turn * .29, angle, .48 * (1-turn));
    reticle.visible = false;
  }
  if (takeName === 'field') {
    subject.y -= Math.max(0, player.position.y - camp.heightAt(player.position.x, player.position.z)) * .78;
    const angle = view.yaw + track(-.9, .63, phase);
    orbit(subject, track(5.5, 9.8, phase), .18 + phase * .21, angle, .2);
    reticle.visible = false;
  }
  if (takeName === 'thunder') {
    subject.z -= 2.5;
    subject.y += .37;
    orbit(subject, 8.1 + 16 * phase ** 2, .25 + phase * .71, track(-.69, .16, phase));
  }
};
window.resetTake = name => {
  takeName = name;
  phase = seconds = 0;
  startRun('trial');
  last = performance.now();
  window.costume.value = Number(['red', 'field', 'thunder', 'play', 'phone'].includes(name));
  view.yaw = .101;
  if (name === 'field') {
    player.position.set(27, camp.heightAt(27, 15), 15);
    view.yaw = -1.91;
    player.facing = Math.PI + view.yaw;
    key('KeyW'); key('ShiftLeft');
    tap('Digit2');
  }
  if (name === 'thunder') tap('Digit3');
  if (name === 'play' || name === 'phone') {
    view.pitch = .46;
    view.yaw = -.135;
    document.getElementById('title').hidden = true;
    document.body.classList.remove('titled', 'menu-open');
    tap('Digit3');
  }
  for (let tick = 0; tick < 4; tick++) frame(last + 1000 / 60);
};
window.shootFrame = (name, frameNo, time, progress) => {
  seconds = time;
  phase = progress;
  if (name === 'play' || name === 'phone') {
    view.yaw = -.44 + .41 * progress;
    if (frameNo === 34) key('KeyF');
    if (frameNo === 36) key('KeyF', false);
    if (frameNo === 49) { key('KeyA'); tap('Space'); }
    if (frameNo === 66) { key('KeyA', false); key('KeyW'); }
    if (frameNo === 90) { tap('Digit2'); key('KeyF'); }
    if (frameNo === 97) key('KeyF', false);
  }
  if (name === 'light') {
    if (frameNo === 21) key('KeyF');
    if (frameNo === 94) key('KeyF', false);
    if (frameNo === 157) { tap('Digit4'); key('KeyF'); }
    if (frameNo === 163) key('KeyF', false);
  }
  if (name === 'red' && frameNo === 131) { key('KeyW'); tap('Space'); }
  if (name === 'field') {
    if (frameNo === 22 || frameNo === 170) tap('Space');
    if (frameNo === 80 || frameNo === 202) key('KeyF');
    if (frameNo === 84 || frameNo === 206) key('KeyF', false);
  }
  if (name === 'thunder') {
    if (frameNo === 63 || frameNo === 164) key('KeyF');
    if (frameNo === 71 || frameNo === 170) key('KeyF', false);
  }
  frame(last + 1000 / fps);
  return renderer.domElement;
};
