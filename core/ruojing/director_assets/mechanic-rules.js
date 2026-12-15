// Shared by the browser game and the bounded search in mechanic-search.js.
// This file has no DOM, wall clock, network, storage or hidden solver state.
const MechanicRules = (() => {
  const names = { U: '上', D: '下', L: '左', R: '右', W: '等待', Z: '回溯', S: '换轨', H: '保持' };
  const has = (level, gene) => level.genes.includes(gene);
  const tile = (l, p) => p < 0 || p >= l.cells.length ? '#' : l.cells[p];
  const count = bits => { let n = 0; while (bits) { n++; bits &= bits - 1; } return n; };
  function mask(i, diagonal) {
    let result = 0;
    for (let j = 0; j < 9; j++) {
      const x = Math.abs(i % 3 - j % 3), y = Math.abs(Math.floor(i / 3) - Math.floor(j / 3));
      if (i === j || (diagonal ? x === 1 && y === 1 : x + y === 1)) result |= 1 << j;
    }
    return result;
  }
  function start(l) {
    return { phase: 'playing', turn: 0, pos: Math.max(0, l.cells.indexOf('A')), lane: 0, score: 0,
      bits: l.bits || 0, rune: -1, prize: false, streak: 0, broken: 0, shield: has(l, 'shield'),
      undo: has(l, 'rewind'), last: null, wait: 0, swapped: 0 };
  }
  function actions(l) {
    const moves = l.family === 'lights' ? Array.from({length: 9}, (_, i) => String(i + 1))
      : l.family === 'pulse' ? ['S', 'H'] : ['U', 'D', 'L', 'R'];
    if (has(l, 'tide') || has(l, 'delay')) moves.push('W');
    if (has(l, 'rewind')) moves.push('Z');
    return moves;
  }
  function gateOpen(l, turn) { return (turn + l.offset) % l.period === 0; }
  function conditions(l, s) {
    if (l.family === 'lights') return { 九灯全亮: s.bits === 511 };
    if (l.family === 'pulse') return { 跑完节拍: s.turn === l.width, 收集足够星光: s.score >= l.target };
    const checks = { 到达出口: tile(l, s.pos) === 'B' };
    if (has(l, 'rune')) checks.已收印记 = s.rune >= 0;
    if (has(l, 'delay')) checks.印记已成熟 = s.rune >= 0 && s.turn - s.rune >= l.delay;
    return checks;
  }
  function step(l, prev, a, resolve) {
    if (a === 'Z' && prev.undo && prev.last && prev.phase !== 'won') return { ...prev.last, last: null, undo: false };
    if (prev.phase !== 'playing') return prev;
    if (a === 'Z' || (a === 'W' && !has(l, 'tide') && !has(l, 'delay'))) return prev;
    const s = { ...prev, turn: prev.turn + 1 };
    if (a === 'W') s.wait++;
    else if (l.family === 'lights') {
      if (!/^[1-9]$/.test(a)) return prev;
      const i = Number(a) - 1;
      if (has(l, 'tide') && i === l.lock && (!prev.wait || !gateOpen(l, s.turn))) return prev;
      const before = count(s.bits);
      s.bits ^= mask(i, has(l, 'diagonal'));
      if (has(l, 'bonus') && i === l.star && !s.prize) {
        s.prize = true; s.score++;
      }
      if (has(l, 'chain')) {
        s.streak = count(s.bits) > before ? s.streak + 1 : 0;
        if (s.streak >= 2) s.score++;
      }
    } else if (l.family === 'pulse') {
      if (a !== 'S' && a !== 'H') return prev;
      if (a === 'S') { s.lane ^= 1; s.swapped++; }
      s.pos = s.lane * l.width + prev.turn;
      const hit = tile(l, s.pos);
      if (hit === '#') {
        if (s.shield) s.shield = false;
        else s.phase = 'lost';
      }
      s.streak = hit === '*' ? s.streak + 1 : 0;
      if (hit === '*') s.score += 1 + Number(has(l, 'chain') && s.streak >= 2);
      if (has(l, 'fee') && a === 'S') s.score--;
    } else {
      const delta = { U: -l.width, D: l.width, L: -1, R: 1 }[a];
      if (!Number.isInteger(delta)) return prev;
      let p = s.pos;
      do {
        const next = p + delta;
        if (a === 'L' && p % l.width === 0 || a === 'R' && p % l.width === l.width - 1) break;
        const cell = tile(l, next);
        if (cell === '#' || (s.broken & (1 << next))) break;
        if (cell === '~' && !gateOpen(l, s.turn)) {
          // A closed gate rejects a move, it cannot be used as a free wait.
          if (s.pos === p) return prev;
          break;
        }
        if (cell === 'K' && s.rune < 0) s.rune = s.turn;
        if (cell === '*' && !s.prize) { s.prize = true; s.score++; }
        if (tile(l, p) === '!') s.broken |= 1 << p;
        p = next;
        if (cell === 'B') break;
      } while (l.family === 'ice');
      if (p === s.pos) return prev;
      s.pos = p;
    }
    if (s.undo) s.last = { ...prev, last: null };
    if (s.phase === 'playing') {
      const tests = conditions(l, s);
      if (resolve ? resolve('level_goal', tests, 'mechanic-rules.js · conditions') : Object.values(tests).every(Boolean)) s.phase = 'won';
      else if (s.turn >= l.limit) s.phase = 'lost';
      if (s.phase === 'won') s.score += (l.winReward || 0) + Math.max(0, l.limit - s.turn) * (l.efficiency || 0);
    }
    return s;
  }
  function play(l, route) {
    let s = start(l);
    for (const a of route) s = step(l, s, a);
    return s;
  }
  return { start, actions, step, play, mask, names, has, conditions, gateOpen };
})();
