(async () => {
  'use strict';
  const $ = id => document.getElementById(id);
  const { parameters } = await (await fetch('tuning.json')).json();
  const tuning = Object.fromEntries(parameters.map(p => [p.id, p.value]));
  const view = createPostcard($('sky'));
  let audio, sound = false, paused = false, round = 0, pace = 1, challenge = 1;
  let last = performance.now(), state, camera, looking;
  const player = { x: 0, y: 0 };
  const goal = { x: 510, y: 0, width: 112 };
  const ring = { x: 255, y: -180 };
  const tests = () => ({ '穿过星环': state.ring, '落在平台上': state.land });
  function cue(name) {
    if (!sound || !audio || audio.state !== 'running') return;
    const notes = { leap: [440, 660], boost: [590, 740], ring: [880, 1109, 1320],
      won: [660, 880, 990, 1320], lost: [392, 294] }[name];
    notes.forEach((pitch, i) => {
      const osc = audio.createOscillator(), volume = audio.createGain();
      const start = audio.currentTime + i * .072;
      osc.type = 'sine';
      osc.frequency.setValueAtTime(pitch, start);
      osc.frequency.exponentialRampToValueAtTime(pitch * 1.015, start + .13);
      volume.gain.setValueAtTime(0, start);
      volume.gain.linearRampToValueAtTime(.055, start + .012);
      volume.gain.exponentialRampToValueAtTime(.0001, start + .28);
      osc.connect(volume).connect(audio.destination);
      osc.start(start); osc.stop(start + .3);
    });
  }
  function reset() {
    round++;
    Object.assign(player, { x: 0, y: 0 });
    state = { phase: 'ready', seconds: 0, peak: 0, ring: false, land: false, boosted: false,
      vx: 0, vy: 0, trail: [], ringAt: -1, boostAt: -1, endAt: -1 };
    camera = { x: 0, y: 0 }; looking = false;
    last = performance.now();
    feedback();
  }
  function feedback() {
    const { phase, boosted, land } = state;
    const playing = phase === 'playing', done = phase === 'won' || phase === 'lost';
    $('result').textContent = phase === 'won' ? '投递成功' : phase === 'lost' ? (land ? '错过星环' : '错过灯塔')
      : playing ? (state.ring ? '星环已点亮' : boosted ? '风羽已展开' : '正在飞行') : '准备启程';
    $('tip').textContent = phase === 'won' ? '星光已送达。试试只跳一次，或在轨迹示范中改变弧线。'
      : phase === 'lost' ? (land ? '穿环后才能投递。试试离地约 0.3 秒时补跳。' :
        player.x < goal.x ? '没有到达平台，试着早点补跳。' : '飞过头了，试试晚一点补跳。')
      : playing ? (boosted ? '观察星环和落点。' : '在上升时再按一次，展开风羽。') : '空格或轻点起跳，上升时再按一次补跳。';
    if (done && (phase === 'won') !== (state.ring && land)) {
      const goals = [!state.ring && '穿环', !land && '落地'].filter(Boolean);
      $('result').textContent = phase === 'won' ? '实验判定通过' : '实验判定未通过';
      $('tip').textContent = goals.length ? '本次更改了原判定。实际未完成' + goals.join('和') + '。'
        : '穿环和落地都已完成。当前副本改变了成功判定。';
    }
    $('ring').classList.toggle('done', state.ring);
    $('land').classList.toggle('done', land);
    $('boost').textContent = boosted ? '风羽已用' : '风羽 ×1';
    $('jump').firstChild.nodeValue = (done ? '再飞一次' : !playing ? '起跳' : boosted ? '飞行中' : '补跳') + ' ';
    $('guide').textContent = looking ? '再按回车返回' : '按回车观察远景';
  }
  function finish(now) {
    state.land = Math.abs(player.x - goal.x) <= goal.width / 2;
    const conditions = tests();
    const win = window.__ruojingResolveRule?.('delivery', conditions, 'orbit.js · finish')
      ?? Object.values(conditions).every(Boolean);
    state.phase = win ? 'won' : 'lost';
    state.endAt = now; state.vx = state.vy = 0;
    feedback(); cue(state.phase);
    dispatchEvent(new CustomEvent('ruojing:outcome', { detail: {
      result: state.phase, level: 1, round, cause: state.boosted ? 'execution' : 'clarity',
    }}));
  }
  function advance(now) {
    const dt = Math.max(0, now - last) / 1000;
    last = now;
    if (paused) return;
    const blend = 1 - Math.exp(-tuning.follow_rate * dt);
    camera.x += ((looking ? 500 : 0) - camera.x) * blend;
    camera.y += ((looking ? -180 : 0) - camera.y) * blend;
    if (state.phase !== 'playing') return;
    // Exact constant-acceleration integration. Resolve the ring crossing and
    // landing analytically inside the frame, including at low refresh rates.
    const g = tuning.gravity, ax = tuning.acceleration;
    const landing = (Math.sqrt(Math.max(0, state.vy ** 2 - 2 * g * player.y)) - state.vy) / g;
    const t = Math.min(dt / pace, landing);
    const x = player.x + state.vx * t + ax * t * t / 2;
    const yAt = time => player.y + state.vy * time + g * time * time / 2;
    if (!state.ring && player.x < ring.x && x >= ring.x) {
      const dx = ring.x - player.x;
      const crossing = 2 * dx / (state.vx + Math.sqrt(Math.max(0, state.vx ** 2 + 2 * ax * dx)));
      state.ring = Math.abs(yAt(crossing) - ring.y) <= tuning.tolerance / challenge;
      if (state.ring) { state.ringAt = now; cue('ring'); feedback(); }
    }
    state.peak = Math.max(state.peak, -yAt(Math.max(0, Math.min(t, -state.vy / g))));
    player.x = x; player.y = yAt(t);
    state.vx += ax * t; state.vy += g * t; state.seconds += t;
    if (!state.trail.length || state.seconds - state.trail.at(-1).t >= .028) {
      state.trail.push({ ...player, t: state.seconds });
    }
    if (t === landing) { player.y = 0; finish(now); }
  }
  function jump() {
    if (paused) return;
    const now = performance.now();
    advance(now);
    if (state.phase !== 'playing') {
      reset();
      state.phase = 'playing'; state.vx = tuning.speed; state.vy = -tuning.jump_speed;
      cue('leap');
    } else if (!state.boosted) {
      state.boosted = true; state.boostAt = now; state.vy -= tuning.boost;
      cue('boost');
    }
    feedback(); render(now);
  }
  function render(now) {
    const time = state.seconds.toFixed(2), height = Math.round(state.peak);
    if ($('flight').textContent !== time + ' s') $('flight').textContent = time + ' s';
    if ($('height').textContent !== '高度 ' + height) $('height').textContent = '高度 ' + height;
    view(now, state, player, camera, ring, goal, tuning.tolerance / challenge);
  }
  function frame(now) {
    if (paused) last = now;
    else { advance(Math.max(now, last)); render(now); }
    requestAnimationFrame(frame);
  }
  function toggleSound() {
    if (!window.AudioContext) return;
    audio ??= new AudioContext();
    if (audio.state === 'suspended') void audio.resume();
    sound = !sound;
    $('sound').textContent = sound ? '音效开' : '音效关';
    $('sound').setAttribute('aria-pressed', String(sound));
    cue('ring');
  }
  $('jump').onclick = $('sky').onclick = jump;
  $('sound').onclick = toggleSound;
  $('reset').onclick = () => { if (!paused) { reset(); render(last); } };
  addEventListener('keydown', event => {
    if (event.repeat || event.ctrlKey || event.altKey || event.metaKey || paused ||
        event.target?.id === 'ruojing-local-director') return;
    if (event.code === 'Space' || event.code === 'ArrowUp') { event.preventDefault(); jump(); }
    if (event.code === 'KeyR') { event.preventDefault(); reset(); }
    if (event.code === 'KeyM') toggleSound();
    if (event.code === 'Enter') { event.preventDefault(); looking = !looking; feedback(); }
  });
  window.__ruojingPauseForEdit = () => { paused = true; return () => { last = performance.now(); paused = false; }; };
  window.__ruojingPredicates = () => [{ id: 'delivery', label: '投递成功', conditions: Object.keys(tests()) }];
  window.__ruojingSetTuning = (id, value) => {
    const spec = parameters.find(p => p.id === id);
    if (!spec || !Number.isFinite(value) || value < spec.min || value > spec.max ||
        Math.abs((value - spec.min) / spec.step - Math.round((value - spec.min) / spec.step)) > .000001) return;
    if (state.phase === 'playing') {
      if (id === 'speed') state.vx += value - tuning.speed;
      if (id === 'jump_speed') state.vy -= value - tuning.jump_speed;
    }
    tuning[id] = value;
    render(performance.now());
    return value;
  };
  addEventListener('ruojing:adapt', event => {
    const detail = event.detail;
    if (Number.isFinite(detail?.pace)) {
      pace = Math.max(1, Math.min(1.5, detail.pace));
      detail.accept?.('pace');
    }
    const scale = detail?.modifiers?.challenge;
    if (Number.isFinite(scale)) {
      challenge = Math.max(.5, Math.min(1.5, scale));
      detail.accept?.('challenge');
    }
  });
  const rounded = n => Math.round(1000 * n) / 1000;
  window.__ruojingInspect = () => ({
    phase: state.phase, ring: state.ring, land: state.land, boosted: state.boosted, peak: rounded(state.peak),
    player: { x: rounded(player.x), y: rounded(player.y) }, camera: { x: rounded(camera.x), y: rounded(camera.y) },
    level: 1, seconds: rounded(state.seconds), pace, challenge, paused,
  });
  reset(); render(last); requestAnimationFrame(frame);
  window.__ruojingReady = true;
})();
