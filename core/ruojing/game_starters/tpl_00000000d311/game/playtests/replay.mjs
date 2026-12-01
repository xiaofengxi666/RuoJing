import assert from 'node:assert/strict';
import rules from '../src/rules.json' with { type: 'json' };
import route from './route.json' with { type: 'json' };
import { boostWindow, inspectRound, startRound, stepRound, tickRate } from '../src/logic.js';

function finishRide(round, move, shortcut) {
  round = stepRound(round, move.direction);
  assert.ok(round.ride, 'Route left the junction in the requested direction');
  if (move.boost && shortcut === 'early') round = stepRound(round, 'boost');
  while (round.ride && round.phase === 'playing') {
    const action = move.boost && shortcut === 'timed' && boostWindow(round) ? 'boost' : null;
    round = stepRound(round, action);
  }
  assert.equal(round.node, move.to);
  return round;
}

function replay(config, shortcut) {
  let round = startRound(config);
  const milestones = [];
  const legs = route.slice(0, config.delivery_goal);
  for (const [index, leg] of legs.entries()) {
    const moves = shortcut === 'detour' && leg.detour ? leg.detour : leg.moves;
    for (const move of moves) round = finishRide(round, move, shortcut);
    const state = inspectRound(round);
    assert.equal(state.lastDelivery, leg.stop);
    assert.equal(state.delivered, index + 1);
    assert.equal(state.phase, index + 1 === legs.length ? 'won' : 'playing');
    milestones.push(state);
  }
  return { milestones, finish: inspectRound(round) };
}

function idleUntilTimeout(config) {
  let round = startRound(config);
  for (let tick = 0; tick < round.deadline; tick++) round = stepRound(round);
  const idle = inspectRound(round);
  assert.equal(idle.phase, 'lost');
  assert.equal(idle.delivered, 0);
  assert.equal(idle.tick, config.time_limit * tickRate);
  assert.equal(idle.secondsLeft, 0);
  return idle;
}

const results = [];
for (const delivery_goal of [3, 5]) {
  for (const time_limit of [45, 60]) {
    const config = { ...rules, delivery_goal, time_limit };
    const timed = replay(config, 'timed');
    for (let attempt = 1; attempt < 3; attempt++) assert.deepEqual(replay(config, 'timed'), timed);
    const detour = replay(config, 'detour').finish;
    const skid = replay(config, 'idle').finish;
    const early = replay(config, 'early').finish;
    assert.equal(timed.finish.cleanShortcuts, 1);
    assert.equal(timed.finish.stars, 3);
    assert.equal(timed.finish.skids, 0);
    assert.equal(timed.finish.charge, 2);
    assert.equal(detour.skids, 0);
    assert.equal(detour.boosts, 0);
    assert.equal(detour.stars, 2);
    assert.equal(skid.skids, 1);
    assert.equal(early.skids, 1);
    assert.equal(early.cleanShortcuts, 0);
    assert.ok(timed.finish.tick < detour.tick && detour.tick < skid.tick);
    results.push({ ...config, repetitions: 3, timed, detour, skid, early, idle: idleUntilTimeout(config) });
  }
}

let revisiting = startRound(rules);
for (const [direction, to] of [['up', 'orchard'], ['down', 'office'], ['up', 'orchard']]) {
  revisiting = finishRide(revisiting, { direction, to }, 'detour');
}
assert.equal(revisiting.delivered.length, 1);
console.log(JSON.stringify({ passed: true, tickRate, revisit_deliveries: revisiting.delivered.length, results }, null, 2));
