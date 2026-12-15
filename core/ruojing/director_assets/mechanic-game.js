(async () => {
  window.__ruojingReady = false;
  const R = MechanicRules, $ = id => document.getElementById(id);
  const [course, tuning] = await Promise.all(['course.json', 'tuning.json'].map(file => fetch(file).then(r => r.json())));
  document.title = course.title;
  const config = Object.fromEntries(tuning.parameters.map(p => [p.id, p.value]));
  let index = 0, l, s, nodes = [], buttons = {}, active = false, swap = false, deadline = 0, last = 0, beat = 0;
  let pacing = 1, difficulty = 1, paused = false, resultTarget;
  const shownTarget = () => s.phase === 'playing' ? l.target : resultTarget;
  const has = gene => R.has(l, gene);
  const pulse = () => l.family === 'pulse';
  const lamps = () => l.family === 'lights';
  const duration = () => Math.round(config.round_seconds * 1000 * pacing / l.width);
  const isOpen = () => R.gateOpen(l, s.turn + 1) && (!lamps() || s.wait > 0);
  const symbols = { A: '起', B: '终', '#': '✕', K: '◆', '*': '★', '!': '◇', '.': '', '~': '≈' };
  function settings() {
    const base = course.levels[index];
    l = { ...base, limit: base.family === 'pulse' ? base.width : config.turn_limit,
      delay: config.maturity ?? base.delay, period: config.gate_period ?? base.period,
      target: Math.round(((base.target || 0) + (config.score_delta || 0)) * difficulty), winReward: config.win_reward, efficiency: config.efficiency };
    // Keep progress through the current beat when a player changes consent mid-run.
    if (pulse() && active && beat > 0 && beat !== duration()) {
      const now = performance.now();
      deadline = now + Math.max(0, deadline - now) * duration() / beat;
      beat = duration();
    }
  }
  function render(note = '') {
    $('chapter').textContent = '星渡   /   第 ' + (index + 1) + ' 关 · 共 ' + course.levels.length + ' 关';
    $('name').textContent = l.name + ' · ' + l.objective;
    $('intro').textContent = [
      pulse() ? '每拍自动前进一列。开始后按一次换轨，不按保持，收集 ★ 并避开 ✕。' :
        lamps() ? '点亮全部九盏灯。每次翻转自身和' + (has('diagonal') ? '斜邻灯。' : '上下左右。') :
        (l.family === 'ice' ? '滑到障碍前停下。' : '每次走一格。') + '从白点抵达「终」。',
      has('tide') && (lamps() ? '锁灯须先等待蓄能，开门回合才能触发。' : '≈ 仅在开门回合能通过。'),
      has('rune') && '先取 ◆。', has('delay') && '印记在 ' + l.delay + ' 回合后成熟。',
      has('bonus') && '顺路取 ★ 能多得一分。', has('fragile') && '◇ 走后碎裂。',
      has('chain') && '连续' + (lamps() ? '增加亮灯' : '命中') + '有加分。', has('fee') && '每次换轨扣一分。',
      has('shield') && '允许一次碰撞。',
    ].filter(Boolean).join('');
    $('turn').textContent = (pulse() ? '节拍 ' : '步数 ') + s.turn + ' / ' + l.limit;
    $('reward').textContent = '得分 ' + s.score + (pulse() ? ' / ' + shownTarget() : '');
    const ended = s.phase !== 'playing';
    $('status').textContent = [has('tide') && ('下一步' + (isOpen() ? '开门' : '关门')),
      has('rune') && (s.rune < 0 ? '未取得印记' : has('delay') && s.turn - s.rune < l.delay ? '成熟还需 ' + (l.delay + s.rune - s.turn) : '已取印'),
      s.shield && '容错 ×1', pulse() && '换轨 ' + s.swapped + ' 次', pulse() && !ended && '每拍 ' + duration() + ' ms',
      s.phase === 'playing' && l.limit - s.turn <= config.warning_turns && '仅剩 ' + (l.limit - s.turn) + (pulse() ? ' 拍' : ' 步')].filter(Boolean).join(' · ');
    $('next').hidden = s.phase !== 'won' || index === course.levels.length - 1;
    $('report').textContent = s.phase === 'won' ? ($('next').hidden ? '全程完成！可以重试另一条路线。' : '达成目标，准备进入下一关。')
      : s.phase === 'lost' ? '本关未完成，' + (s.undo ? '可回溯一步或重试。' : '重试时换个策略。')
      : note || (pulse() && active ? (swap ? '下一拍换轨' : '下一拍保持') : '');
    for (const [i, node] of nodes.entries()) {
      if (lamps()) {
        const glow = !!(s.bits & (1 << i)), lock = has('tide') && i === l.lock;
        node.textContent = lock ? (isOpen() ? '开' : '锁') : has('bonus') && !s.prize && l.star === i ? '★' : i + 1;
        node.className = glow ? 'glow' : '';
        node.ariaLabel = '灯 ' + (i + 1) + (glow ? ' 亮' : ' 灭') + (lock ? ' 潮汐门' : '');
        node.disabled = ended;
      } else {
        const code = (s.broken & (1 << i)) ? '#' : l.cells[i];
        const taken = code === 'K' && s.rune >= 0 || code === '*' && (pulse() ? i % l.width < s.turn : s.prize);
        node.textContent = taken ? '' : symbols[code];
        node.className = [code === '#' ? 'wall' : '*K!'.includes(code) ? 'special' : '',
          code === '~' && !isOpen() ? 'locked' : '',
          (!pulse() && s.pos === i || pulse() && s.turn > 0 && s.pos === i) ? 'hero' : '',
          pulse() && i % l.width === s.turn && Math.floor(i / l.width) === (s.lane ^ Number(swap)) ? 'upcoming' : ''].join(' ');
      }
    }
    for (const [a, button] of Object.entries(buttons)) {
      button.disabled = a === 'Z' ? !s.undo || !s.last || s.phase === 'won' : ended;
      if (a === 'S') button.textContent = !active ? '开始' : swap ? '取消换轨' : '下一拍换轨';
    }
  }
  function move(a) {
    if (paused) return;
    const prev = s;
    s = R.step(l, s, a, window.__ruojingResolveRule);
    if (s === prev) { render('当前无法执行，请观察地形或门的状态。'); return; }

    if (s.phase !== 'playing') {
      active = false;
      // A win can synchronously reset assistance. Report the target used for this attempt.
      resultTarget = l.target;
      window.dispatchEvent(new CustomEvent('ruojing:outcome', { detail: { result: s.phase, level: index + 1, turns: s.turn } }));
    }
    render();
  }
  function act(a) {
    if (a !== 'S') { move(a); return; }
    if (paused || s.phase !== 'playing') return;
    if (!active) { active = true; beat = duration(); deadline = performance.now() + beat; }
    else swap = !swap;
    render();
  }
  function reset() {
    if (course.levels[index].family !== 'pulse' || s?.phase === 'won') { pacing = 1; difficulty = 1; }
    settings();
    s = R.start(l);
    active = swap = false;
    $('progress').hidden = !pulse();
    $('progress').value = 0;
    const board = $('board');
    board.replaceChildren(); board.className = l.family; board.style.setProperty('--cols', l.width);
    nodes = Array.from(l.cells, (_, i) => {
      const node = document.createElement(lamps() ? 'button' : 'div');
      if (lamps()) { node.id = 'tile-' + (i + 1); node.onclick = () => move(String(i + 1)); }
      board.append(node); return node;
    });
    buttons = {};
    $('controls').replaceChildren();
    for (const a of R.actions(l)) {
      if (a === 'H' || /^[1-9]$/.test(a)) continue;
      const button = document.createElement('button');
      button.id = 'move-' + a;
      button.textContent = R.names[a]; button.onclick = () => act(a);
      $('controls').append(button); buttons[a] = button;
    }
    $('keys').textContent = (pulse() ? '空格开始 / 切换' : lamps() ? '数字 1 至 9' : '方向键移动')
      + (buttons.W ? ' · 空格等待' : '') + (buttons.Z ? ' · Z 回溯' : '') + ' · R 重试';
    render();
  }
  function tick(time) {
    if (paused || document.hidden) deadline += Math.max(0, time - last);
    else if (active) {
      if (time >= deadline) {
        const action = swap ? 'S' : 'H';
        swap = false;
        move(action);
        beat = duration(); deadline = time + beat;
      }
      $('progress').value = 1 - (deadline - time) / beat;
    }
    last = time;
    requestAnimationFrame(tick);
  }
  addEventListener('keydown', e => {
    if (e.repeat || e.altKey || e.ctrlKey || e.metaKey) return;
    const action = { ArrowLeft:'L', ArrowRight:'R', ArrowUp:'U', ArrowDown:'D',
      KeyZ:'Z', Space: pulse() ? 'S' : 'W' }[e.code] || (/^Digit[1-9]$/.test(e.code) ? e.code[5] : '');
    if (e.code === 'KeyR') reset();
    else if (R.actions(l).includes(action)) { e.preventDefault(); act(action); }
  });
  $('reset').onclick = reset;
  $('next').onclick = () => { if (s.phase === 'won' && index + 1 < course.levels.length) { index++; reset(); } };
  window.__ruojingPredicates = () => [{ id: 'level_goal', label: '本关达成', conditions: Object.keys(R.conditions(l, s)) }];
  window.__ruojingPauseForEdit = () => { paused = true; return () => { paused = false; }; };
  window.__ruojingSetTuning = (id, value) => {
    const p = tuning.parameters.find(item => item.id === id);
    if (!p || !Number.isInteger(value) || value < p.min || value > p.max) return;
    config[id] = value; settings(); render(); return value;
  };
  window.__ruojingInspect = () => {
    const { last, ...state } = s;
    return { ...state, level: index + 1, family: l.family, active, swap, paused,
      ...(pulse() ? { scoreTarget: shownTarget(), beatMs: duration() } : {}) };
  };
  addEventListener('ruojing:adapt', e => {
    const value = e.detail?.pace;
    if (!pulse()) return;
    if (Number.isFinite(value)) {
      pacing = Math.max(.8, Math.min(1.5, value));
    }
    const factor = e.detail?.modifiers?.challenge;
    if (Number.isFinite(factor)) difficulty = Math.max(.5, Math.min(1.5, factor));
    settings();
    render();
    if (Number.isFinite(value)) e.detail.accept?.('pace');
    if (Number.isFinite(factor)) e.detail.accept?.('challenge');
  });
  reset(); requestAnimationFrame(tick);
  window.__ruojingReady = true;
})();
