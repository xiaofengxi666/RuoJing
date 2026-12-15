// Only the creator runs the search. The playable build contains no solutions.
function solveLesson(spec) {
  const R = MechanicRules, { family, objective, genes, limit, period, delay, seed, prior, seconds } = spec;
  let rng = seed >>> 0, states = 0;
  const rejected = {};
  const pick = n => { rng = (Math.imul(rng, 1664525) + 1013904223) >>> 0; return Math.floor(rng / 4294967296 * n); };
  const has = name => genes.includes(name);
  const pulse = family === 'pulse', lights = family === 'lights';
  const trade = objective === 'choice' || objective.endsWith('_choice');
  const needWait = ['wait', 'combine', 'wait_choice', 'combine_choice'].includes(objective);
  // Some gate periods can be bypassed by circling before a gate.
  // Put the gate at the entrance, then add a detour for a richer win.
  // The ordinary solver must still check every constraint on this layout.
  function gateAndFork(l) {
    const ice = family === 'ice';
    const bottom = 3 + pick(2);
    const rows = (ice ? ['A~..#', '###.#', '###.#', '###.#', '#####']
                      : ['A~...', '####.', '####B', '#####', '#####']).map(row => [...row]);
    if (ice) {
      rows[bottom] = [...(has('bonus') ? '#...*' : '#...#')];
      rows[bottom - 1] = [...'B.#.#'];
      if (has('fragile')) rows[1][3] = '!';
    } else {
      if (has('bonus')) rows[1][1 + pick(2)] = '*';
      if (has('fragile')) rows[0][3] = '!';
    }
    if (has('rune')) rows[0][2] = 'K';
    const flip = pick(8);
    const cells = [];
    for (let y = 0; y < 5; y++) {
      for (let x = 0; x < 5; x++) {
        const i = flip & 1 ? 4 - x : x, j = flip & 2 ? 4 - y : y;
        cells.push(flip & 4 ? rows[i][j] : rows[j][i]);
      }
    }
    const longest = (ice ? 5 : 6) + (has('bonus') ? (ice ? 1 : 2) : 0);
    const waits = 1 + pick(Math.min(period - 1, Math.max(1, limit - longest)));
    return { ...l, cells: cells.join(''), offset: period - 1 - waits };
  }
  function board(index) {
    const l = { family, genes, limit, period, offset: pick(period), delay, seconds, cells: '', width: 5 };
    if (pulse) {
      l.width = Math.min(10, limit); l.limit = l.width;
      const rows = [[], []];
      let lane = 0, streak = 0, score = 0;
      for (let i = 0; i < l.width; i++) {
        const change = pick(2);
        lane ^= change;
        const light = pick(5) !== 0;
        rows[lane].push(light ? '*' : '.');
        rows[1 - lane].push(pick(4) === 0 ? '#' : '.');
        streak = light ? streak + 1 : 0;
        score += Number(light) + Number(has('chain') && streak >= 2) - Number(has('fee') && change);
      }
      l.cells = rows.flat().join('');
      l.target = Math.max(2, score - (trade ? 3 : 1));
      return l;
    }
    if (lights) {
      l.width = 3; l.cells = '.........'; l.bits = 511;
      l.lock = pick(9); l.star = pick(9);
      if (has('tide') && has('bonus') && l.star === l.lock) l.star = (l.star + 1) % 9;
      const pool = Array.from({ length: 9 }, (_, i) => i);
      const n = needWait ? 1 : 2 + pick(3);
      for (let j = 0; j < n; j++) {
        const i = pool.splice(has('tide') && j === 0 ? l.lock : pick(pool.length), 1)[0];
        l.bits ^= R.mask(i, has('diagonal'));
      }
      if (needWait) l.offset = period - 2;
      return l;
    }
    if (needWait && index % (trade ? 4 : 24) === 0) return gateAndFork(l);
    const cells = Array.from({ length: 25 }, () => pick(100) < (family === 'ice' ? 30 : 24) ? '#' : '.');
    const slots = Array.from({ length: 25 }, (_, i) => i);
    const put = (char, index = slots[pick(slots.length)]) => {
      cells[index] = char; slots.splice(slots.indexOf(index), 1);
    };
    if (has('tide')) {
      put('B', 4); put('#', 9); put('~', 3); put('.', 2); put('#', 8);
      // Require a turn into the gate. With a long horizontal runway, the
      // closed gate itself can act as a brake and consume a free turn.
      if (family === 'ice') {
        put('#', 1); put('.', 7);
        if (pick(2)) { put('.', 12); put('#', 11); put('#', 13); }
      }
    } else put('B');
    put('A');
    if (has('rune')) put('K');
    if (has('bonus')) put('*');
    if (has('fragile')) for (let i = 0; i < 4; i++) put('!');
    l.cells = cells.join('');
    return l;
  }

  // Equal states reached later cannot improve a shortest solution. Include
  // phase, delayed resource age, disappearing cells and reward in the key.
  // A rewind restores the exact parent and consumes a token, so it cannot
  // create a shorter path or bypass a mandatory wait.
  function search(l, allowWait, alternatives) {
    const queue = [{ s: R.start(l), path: '' }], wins = [];
    const choices = R.actions(l).filter(a => a !== 'Z' && (a !== 'W' || allowWait));
    const visited = new Set();
    let statesHere = 0;
    for (let head = 0; head < queue.length; head++) {
      const { s, path } = queue[head];
      if (++statesHere > 3500 || ++states > 60000) return { reason: 'budget' };
      for (const a of choices) {
        const next = R.step(l, s, a);
        if (next === s) continue;
        if (next.phase === 'lost') continue;
        const route = path + a;
        if (next.phase === 'won') {
          const win = { route, score: next.score, cost: pulse ? next.swapped : next.turn, waits: next.wait };
          if (!allowWait && needWait) return { wins: [win] };
          if (!alternatives) return { wins: [win] };
          if (!wins.some(other => other.score === win.score && other.cost === win.cost)) wins.push(win);
          continue;
        }
        const age = next.rune < 0 ? -1 : Math.min(l.delay, next.turn - next.rune);
        const key = pulse ? [next.turn, next.lane, next.score, next.streak, next.shield, next.swapped]
          : [next.pos, next.bits, has('tide') ? next.turn % period : 0, lights && has('tide') && next.wait > 0, age, next.broken, next.prize,
            lights && alternatives ? next.score : 0, lights && alternatives ? next.streak : 0];
        const id = key.join('.');
        if (!visited.has(id)) {
          visited.add(id);
          queue.push({ s: next, path: route });
        }
      }
    }
    return { wins };
  }

  // Find a reproducible input prefix for each mechanism. Optional mechanics
  // need not be on a shortest path, but must be observable in this level.
  function demonstrate(l, routes) {
    const witnesses = {}, moves = R.actions(l).filter(a => a !== 'Z');
    const shortest = routes[0].route;
    if (has('rewind')) {
      const sequence = shortest[0] + 'Z' + shortest;
      const replay = R.play(l, sequence);
      if (replay.phase !== 'won' || replay.undo) return { reason: 'undo' };
      witnesses.rewind = sequence;
    }
    function probe(prev, a, s, path) {
      if (has('tide') && !witnesses.tide && a !== 'W') {
        // A blocked action is a useful witness only if opening this gate
        // would actually move the player or flip the selected lamp.
        const unlocked = lights ? { ...l, genes: genes.filter(g => g !== 'tide') } : { ...l, period: 1 };
        const free = R.step(unlocked, prev, a);
        if (s.bits !== free.bits || s.pos !== free.pos) witnesses.tide = path;
      }
      if (s === prev) return;
      if (has('fragile') && s.broken !== prev.broken) witnesses.fragile ||= path;
      if (has('rune') && s.rune >= 0) witnesses.rune ||= path;
      if (has('delay') && s.rune >= 0 && s.turn - s.rune === l.delay) witnesses.delay ||= path;
      if (has('bonus') && s.prize && s.score > prev.score) witnesses.bonus ||= path;
      if (has('diagonal') && s.bits !== prev.bits && (s.bits ^ prev.bits) !== R.mask(+a - 1, false)) witnesses.diagonal ||= path;
      if (has('chain') && s.streak >= 2 && a !== 'W') {
        const plain = R.step({ ...l, genes: genes.filter(g => g !== 'chain') }, prev, a);
        if (plain.score < s.score) witnesses.chain ||= path;
      }
      if (has('shield') && !prev.shield && s.phase === 'lost' && l.cells[s.pos] === '#') witnesses.shield ||= path;
      if (has('fee') && a === 'S') {
        const free = R.step({ ...l, genes: genes.filter(g => g !== 'fee') }, prev, a);
        if (free.score === s.score + 1) witnesses.fee ||= path;
      }
    }
    let decisions = 0;
    for (const item of routes) {
      let s = R.start(l), path = '';
      for (const a of item.route) {
        const options = moves.filter(m => R.step(l, s, m) !== s);
        if (item === routes[0] && options.length > 1) decisions++;
        const next = R.step(l, s, a);
        path += a;
        probe(s, a, next, path);
        s = next;
      }
      if (s.phase !== 'won' || s.score !== item.score || (pulse ? s.swapped : s.turn) !== item.cost) return { reason: 'replay' };
    }
    if (!decisions) return { reason: 'choice' };
    if (has('fragile') && !witnesses.fragile) return { reason: 'inactive' };
    // Look beyond the winning route for the optional reward, a second hit,
    // or an attempt to move before the gate opens.
    const queue = [{ s: R.start(l), path: '' }], seen = new Set();
    for (let head = 0; head < queue.length && genes.some(g => !witnesses[g]); head++) {
      if (++states > 60000 || head >= 800) return { reason: 'budget' };
      const { s, path } = queue[head];
      for (const a of moves) {
        const next = R.step(l, s, a);
        probe(s, a, next, path + a);
        if (next === s || next.phase !== 'playing') continue;
        const key = [next.turn, next.bits, next.pos, next.shield, next.streak, next.rune, next.prize,
          next.broken, next.wait > 0].join('.');
        if (!seen.has(key)) {
          seen.add(key);
          queue.push({ s: next, path: path + a });
        }
      }
    }
    return genes.some(g => !witnesses[g]) ? { reason: 'inactive' } : { decisions, witnesses };
  }

  function evaluate(l) {
    if (l.bits === 511 || R.play(l, pulse ? 'H'.repeat(l.limit) : '').phase === 'won') return { reason: 'idle' };
    const moves = R.actions(l).filter(a => a !== 'Z');
    if (moves.some(a => R.play(l, a.repeat(l.limit)).phase === 'won')) return { reason: 'constant' };
    if (prior.some(route => R.play(l, route).phase === 'won')) return { reason: 'transfer' };
    if (has('shield') && l.cells.split('#').length < 3) return { reason: 'inactive' };
    if (needWait) {
      const without = search(l, false, false);
      if (without.reason) return without;
      if (without.wins.length) return { reason: 'skip_wait' };
    }
    const check = search(l, true, trade);
    if (check.reason) return check;
    if (!check.wins.length) return { reason: 'unsolved' };
    let routes = [check.wins[0]];
    if (trade) {
      const byCost = check.wins.sort((a,b) => a.cost - b.cost || b.score - a.score);
      const richer = byCost.filter(item => item.cost > byCost[0].cost && item.score > byCost[0].score)
        .sort((a,b) => b.score - a.score || a.cost - b.cost)[0];
      if (!richer) return { reason: 'trade' };
      routes = [byCost[0], richer];
    }
    const shortest = routes[0].route;
    if (shortest.length < 2 || (objective === 'intro' && routes[0].waits > 0)) return { reason: 'intro' };
    if (objective === 'rhythm' && !shortest.includes('H')) return { reason: 'timing' };
    const evidence = demonstrate(l, routes);
    if (evidence.reason) return evidence;
    // A near miss must differ in one choice, with the same input count.
    let miss = '';
    for (let i = shortest.length - 1; i >= 0 && !miss; i--) {
      for (const a of moves) {
        if (a === shortest[i]) continue;
        const route = shortest.slice(0, i) + a + shortest.slice(i + 1);
        const s = R.play(l, route);
        if (s.phase !== 'won' && s.turn === shortest.length && (!spec.close || s.phase === 'lost')) { miss = route; break; }
      }
    }
    if (spec.close && !miss) return { reason: 'near' };
    return { routes, miss, ...evidence };
  }

  for (let i = 1; i <= 300 && states < 60000; i++) {
    const level = board(i), check = evaluate(level);
    if (!check.reason) return { level, ...check, states, tried: i, rejected, mandatory_wait: needWait, prior: prior.length };
    rejected[check.reason] = (rejected[check.reason] || 0) + 1;
  }
  return { rejected, states };
}
