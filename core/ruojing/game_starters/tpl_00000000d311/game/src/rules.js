export const places = {
  office: { x: 138, y: 500, name: '邮局', roof: '#ac5439' },
  orchard: { x: 160, y: 292, name: '杏树坡', roof: '#df8c38' },
  spring: { x: 325, y: 186, name: '山泉屋', roof: '#458886' },
  ridge: { x: 551, y: 139, name: '石脊长坡' },
  bridge: { x: 579, y: 364, name: '溪桥口', roof: '#ab613e' },
  mill: { x: 866, y: 223, name: '老磨坊', roof: '#b75c42' },
  watch: { x: 954, y: 512, name: '望峰台', roof: '#77769e' },
  garden: { x: 668, y: 587, name: '香草园', roof: '#9a7c35' },
  weaver: { x: 312, y: 596, name: '织布坊', roof: '#5b799b' },
};

// Direction prompts at both ends follow the first bend out of the junction.
export const trails = [
  { from: 'office', to: 'orchard', forward: 'up', back: 'down', bend: [104, 380, 185, 374], ticks: 40 },
  { from: 'office', to: 'weaver', forward: 'right', back: 'left', bend: [196, 498, 220, 609], ticks: 43 },
  { from: 'orchard', to: 'spring', forward: 'right', back: 'left', bend: [218, 264, 213, 201], ticks: 42 },
  { from: 'spring', to: 'ridge', forward: 'right', back: 'left', bend: [381, 116, 488, 112], ticks: 65, climb: true },
  { from: 'ridge', to: 'bridge', forward: 'down', back: 'up', bend: [610, 194, 505, 272], ticks: 57, climb: true },
  { from: 'spring', to: 'bridge', forward: 'down', back: 'left', bend: [352, 248, 430, 345], ticks: 57, shortcut: true },
  { from: 'bridge', to: 'mill', forward: 'right', back: 'left', bend: [676, 338, 764, 148], ticks: 59 },
  { from: 'mill', to: 'watch', forward: 'down', back: 'up', bend: [962, 268, 1011, 399], ticks: 61 },
  { from: 'bridge', to: 'garden', forward: 'down', back: 'up', bend: [535, 470, 549, 543], ticks: 48 },
  { from: 'garden', to: 'watch', forward: 'right', back: 'left', bend: [813, 602, 878, 596], ticks: 56 },
  { from: 'weaver', to: 'garden', forward: 'right', back: 'left', bend: [434, 574, 574, 634], ticks: 67 },
];

const directions = ['up', 'down', 'left', 'right'];
export const tickRate = 30;
export const maxCharge = 2;
export const mudWindow = [0.27, 0.62];
const deliveryPlaces = ['orchard', 'spring', 'weaver', 'bridge', 'mill', 'garden', 'watch'];
const junctions = Object.fromEntries(Object.keys(places).map(id => [id, {}]));
for (const [index, trail] of trails.entries()) {
  junctions[trail.from][trail.forward] = { trail: index, reverse: false, to: trail.to };
  junctions[trail.to][trail.back] = { trail: index, reverse: true, to: trail.from };
}

export function pathPoint(trail, t) {
  const { x: x0, y: y0 } = places[trail.from];
  const { x: x3, y: y3 } = places[trail.to];
  const [x1, y1, x2, y2] = trail.bend;
  const back = 1 - t;
  return {
    x: back ** 3 * x0 + 3 * back ** 2 * t * x1 + 3 * back * t ** 2 * x2 + t ** 3 * x3,
    y: back ** 3 * y0 + 3 * back ** 2 * t * y1 + 3 * back * t ** 2 * y2 + t ** 3 * y3,
  };
}

function selectStops(seed) {
  const pool = [...deliveryPlaces];
  for (let index = pool.length - 1; index > 0; index--) {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
    const pick = Math.floor(seed / 4294967296 * (index + 1));
    [pool[index], pool[pick]] = [pool[pick], pool[index]];
  }
  return pool.slice(0, 5);
}

export function newRound(rules) {
  return {
    phase: 'ready', node: 'office', position: { x: places.office.x, y: places.office.y }, heading: -Math.PI / 2,
    ride: null, queued: '', tick: 0, deadline: rules.time_limit * tickRate, goal: rules.delivery_goal,
    activeStops: selectStops(rules.seed), delivered: [], charge: maxCharge,
    boostedUntil: 0, boosts: 0, cleanShortcuts: 0, skids: 0, event: '',
  };
}

export function startRound(rules) {
  return { ...newRound(rules), phase: 'playing' };
}

export function createState(seed, config) {
  return startRound({ ...config, seed });
}

export function step(round, action) {
  return stepRound(round, action);
}

function beginRide(round, direction) {
  const exit = junctions[round.node][direction];
  if (exit) {
    round.ride = { ...exit, progress: 0, clean: false, slip: 0, missed: false };
    round.event = trails[exit.trail].shortcut ? 'shortcut' : 'ride';
  }
}

export function boostWindow(round) {
  const ride = round.ride;
  return !!(ride && trails[ride.trail].shortcut && !ride.clean && !ride.missed
    && ride.progress >= mudWindow[0] && ride.progress < mudWindow[1]);
}

function pedal(round) {
  const ride = round.ride;
  if (!ride || !round.charge || round.tick < round.boostedUntil) return;
  round.charge--;
  if (trails[ride.trail].shortcut) {
    if (!boostWindow(round)) {
      round.event = 'miss';
      return;
    }
    ride.clean = true;
    round.cleanShortcuts++;
  }
  round.boosts++;
  round.boostedUntil = round.tick + 33;
  round.event = ride.clean ? 'clean' : 'boost';
}

function advanceRide(round) {
  const ride = round.ride;
  const trail = trails[ride.trail];
  if (trail.shortcut && ride.progress >= mudWindow[1] && !ride.clean && !ride.missed) {
    ride.missed = true;
    ride.slip = 108;
    round.skids++;
    round.event = 'skid';
  }
  let speed = 1;
  if (ride.slip > 0) {
    ride.slip--;
    speed = 0.12;
  } else if (round.tick < round.boostedUntil) {
    speed = 1.9;
  }
  // Keep the final meters readable as the rider reaches a junction.
  const arrivalSpeed = Math.min(1, 0.53 + 2.8 * (1 - ride.progress));
  ride.progress = Math.min(1, ride.progress + speed * arrivalSpeed / trail.ticks);
  const position = pathPoint(trail, ride.reverse ? 1 - ride.progress : ride.progress);
  round.heading = Math.atan2(position.y - round.position.y, position.x - round.position.x);
  round.position = position;
  if (ride.progress < 1) return;
  round.node = ride.to;
  round.ride = null;
  round.boostedUntil = 0;
  if (round.activeStops.includes(round.node) && !round.delivered.includes(round.node)) {
    round.delivered = [...round.delivered, round.node];
    round.charge = Math.min(maxCharge, round.charge + 1);
    round.event = 'delivery';
  }
}

export function stepRound(round, action) {
  if (round.phase !== 'playing') return round;
  const next = { ...round, ride: round.ride && { ...round.ride }, tick: round.tick + 1, event: '' };
  if (directions.includes(action)) next.queued = action;
  if (!next.ride && next.queued) {
    beginRide(next, next.queued);
    next.queued = '';
  }
  if (action === 'boost') pedal(next);
  if (next.ride) advanceRide(next);
  if (next.delivered.length >= next.goal) next.phase = 'won';
  else if (next.tick >= next.deadline) next.phase = 'lost';
  return next;
}

export function choicesAt(round) {
  return junctions[round.ride?.to ?? round.node];
}

export function inspectRound(round) {
  const timeLimit = round.deadline / tickRate;
  const secondsLeft = Math.max(0, Math.ceil((round.deadline - round.tick) / tickRate));
  const parSeconds = Math.ceil(timeLimit * .28) + (round.goal - 3) * 3;
  const quick = round.tick <= parSeconds * tickRate;
  const stars = round.phase === 'won'
    ? 1 + Number(quick) + Number(quick && round.cleanShortcuts > 0 && !round.skids)
    : 0;
  return {
    phase: round.phase, node: round.node, position: { ...round.position }, tick: round.tick,
    moving: !!round.ride, track: round.ride ? round.ride.trail : null, progress: round.ride?.progress ?? 0,
    boostWindow: boostWindow(round), charging: round.tick < round.boostedUntil, charge: round.charge,
    goal: round.goal, timeLimit, secondsLeft, parSeconds, activeStops: [...round.activeStops],
    delivered: round.delivered.length, lastDelivery: round.delivered.at(-1) ?? '',
    boosts: round.boosts, cleanShortcuts: round.cleanShortcuts, skids: round.skids, stars,
  };
}

export function createEnvironment(config) {
  let round, remaining, pending, events;
  const result = () => round.phase === 'won' ? 'win' : round.phase === 'lost' ? 'lose' : '';
  const seconds = () => round.tick / tickRate;
  // Keep the observed trajectory stable across V8 and QuickJS without rounding the simulation.
  const rounded = value => Number(value.toFixed(6));

  function observe() {
    const states = inspectRound(round);
    const position = { x: rounded(states.position.x), y: rounded(states.position.y) };
    states.position = position;
    states.progress = rounded(states.progress);
    const outcome = result();
    return {
      ready: true, runtime: 'web-rules', time: seconds(),
      phase: outcome ? 'over' : 'playing', result: outcome, message: '',
      states, score: states.delivered, events: events.map(event => ({ ...event })),
      entities: [{ id: 1, type: 'Courier', p: [position.x, position.y, 0], props: { node: states.node } }],
      players: [1],
    };
  }

  function reset(seed = 1) {
    if (!Number.isInteger(seed) || seed < 0 || seed > 0xffffffff) throw new RangeError('seed must be a uint32');
    round = createState(seed, config);
    remaining = 0;
    pending = [];
    events = [];
    return observe();
  }

  function advance({ action } = {}, dt = 1 / 60) {
    if (!Number.isFinite(dt) || dt <= 0 || dt > 1) throw new RangeError('dt must be in (0, 1]');
    if (action !== undefined && action !== 'wait' && action !== 'boost' && !directions.includes(action))
      throw new RangeError('Unknown courier action');
    events = [];
    if (round.phase !== 'playing') return observe();
    if (action && action !== 'wait' && pending.length < 3) pending.push(action);
    remaining += dt * tickRate;
    const ticks = Math.floor(remaining + 1e-9);
    remaining = Math.max(0, remaining - ticks);
    for (let i = 0; i < ticks && round.phase === 'playing'; i++) {
      const before = round;
      round = stepRound(round, pending.shift());
      for (const [name, from, to] of [
        ['delivered', before.delivered.length, round.delivered.length], ['skids', before.skids, round.skids],
      ]) {
        if (from !== to) events.push({ type: 'state.changed', time: seconds(), state: name, before: from, value: to });
      }
      if (round.phase !== 'playing') events.push({ type: 'game.ended', time: seconds(), outcome: result() });
    }
    return observe();
  }

  reset(config.seed);
  return Object.freeze({ version: 1, reset, step: advance, observe });
}
