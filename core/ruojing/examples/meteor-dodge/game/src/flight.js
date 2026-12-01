export const TRACK_WIDTH = 720
export const SHIP_DEPTH = 620
export const TRIAL_SECONDS = 30
export const ROUTE_SECONDS = 66
export const SHIELD_MAX = 3
export const RELAY_MAX = 3
export const RELAY_X = 548
export const RELAY_DEPTH = 345
export const BOOST_COST = 45
export const SHIP_RADIUS = 13

const BOOST_SECONDS = 0.8
const BEACON_APPROACH = 3.2
const BEACON_RADIUS = 70
const LOCK_RANGE = 152
const PULSE_COOLDOWN = .32
const ROCK_TYPES = {
  straight: { speed: 224, radius: 27, drift: 0 },
  drift: { speed: 248, radius: 25, drift: 48 },
  heavy: { speed: 276, radius: 42, drift: 0 },
  fast: { speed: 325, radius: 22, drift: 30 },
}

export const SECTORS = [
  {
    name: '外环碎石带', start: 0, beacon: { time: 18, lane: 4 },
    threats: [[7.2, 190, 4.4, 1]],
    waves: [
      [0.65, 'straight', [3]], [3.5, 'straight', [1, 5]], [5.6, 'straight', [0, 3, 6]],
      [8, 'straight', [2, 4]], [10.2, 'heavy', [1, 5]], [12.8, 'straight', [0, 3, 6]],
      [18.8, 'straight', [2, 5]],
    ],
  },
  {
    name: '余烬风暴', start: 22, beacon: { time: 40, lane: 2 },
    threats: [[22.8, 332, 3.8, 1], [25.1, 700, 4.4, 2], [31.5, 115, 5.2, 2], [35.4, 708, 4.5, 1]],
    waves: [
      [22, 'drift', [2, 4]], [24.3, 'heavy', [0, 3]], [26.2, 'drift', [1, 5, 6]],
      [28.6, 'fast', [2, 4]], [30.5, 'heavy', [1, 4, 6]], [32.5, 'drift', [0, 2, 5]],
      [34.4, 'fast', [1, 3, 6]], [40.7, 'heavy', [2, 4]],
    ],
  },
  {
    name: '裂隙出口', start: 44, beacon: { time: 63, lane: 5 },
    threats: [[44.5, 290, 3.8, 2], [47.2, 695, 3.7, 1], [51.5, 100, 4.1, 2],
      [55.4, 698, 4.3, 2], [56.8, 250, 4.1, 1]],
    waves: [
      [44, 'fast', [0, 3, 5]], [45.5, 'heavy', [1, 4]], [47, 'drift', [0, 2, 5, 6]],
      [49.2, 'heavy', [0, 3, 6]], [50.7, 'fast', [1, 4, 5]], [52.2, 'drift', [0, 2, 3, 6]],
      [54.4, 'heavy', [1, 3, 5]], [56.3, 'fast', [0, 2, 4, 6]], [58, 'drift', [1, 3, 5]],
    ],
  },
]

const WAVES = SECTORS.flatMap(sector => sector.waves)
const THREATS = SECTORS.flatMap(sector => sector.threats)
export const clamp = (value, min, max) => Math.min(max, Math.max(min, value))
const laneX = lane => TRACK_WIDTH * (lane + 1) / 8

export function newFlight() {
  return {
    time: 0, score: 0, bonus: 0, sector: 0, wave: 0, beacons: 0, beacon: null,
    endless: false, nextWave: ROUTE_SECONDS + 1, endlessWave: 0, outcome: null,
    grazes: 0, chain: 0, shield: SHIELD_MAX, charge: 50, boost: 0, immunity: 0,
    relayShield: RELAY_MAX, intercepts: 0, threatIndex: 0, nextThreat: ROUTE_SECONDS + 3,
    threats: [], cooldown: 0, loss: null,
    player: { x: TRACK_WIDTH / 2, velocity: 0 }, rocks: [],
  }
}

export function activateBoost(flight, notify) {
  if (flight.charge < BOOST_COST || flight.boost > 0) return
  flight.charge -= BOOST_COST
  flight.boost = BOOST_SECONDS
  notify('boost', flight.player.x)
}

export function continueFlight(flight) {
  flight.endless = true
  flight.outcome = null
}

export function lockedComet(flight) {
  let closest = null
  for (const comet of flight.threats) {
    if (Math.abs(comet.x - flight.player.x) <= LOCK_RANGE && (!closest || comet.deadline < closest.deadline)) {
      closest = comet
    }
  }
  return closest
}

export function firePulse(flight, notify) {
  if (flight.cooldown > 0) return
  const comet = lockedComet(flight)
  if (!comet) return
  flight.cooldown = PULSE_COOLDOWN
  comet.armor--
  const detail = { depth: comet.depth, fromX: flight.player.x, radius: comet.radius, variant: comet.variant }
  if (comet.armor > 0) {
    notify('pulse', comet.x, 0, detail)
    return
  }
  flight.threats.splice(flight.threats.indexOf(comet), 1)
  flight.intercepts++
  flight.bonus += 160
  flight.charge = Math.min(100, flight.charge + 12)
  notify('intercept', comet.x, 160, detail)
}

function spawnComet(flight, start, x, duration, armor) {
  flight.threats.push({ start, deadline: start + duration, startX: x, x, depth: 0,
    radius: 24 + armor * 6, variant: (flight.threatIndex + flight.endlessWave) % 3, armor })
}

function advanceThreats(flight, notify) {
  while (flight.threatIndex < THREATS.length && flight.time >= THREATS[flight.threatIndex][0]) {
    spawnComet(flight, ...THREATS[flight.threatIndex++])
  }
  if (flight.endless && flight.time >= flight.nextThreat) {
    const x = flight.endlessWave % 2 ? 125 : 690
    spawnComet(flight, flight.nextThreat, x, 3.9, 2)
    flight.nextThreat += 4.4
  }
  flight.threats = flight.threats.filter(comet => {
    const progress = clamp((flight.time - comet.start) / (comet.deadline - comet.start), 0, 1)
    comet.x = comet.startX + (RELAY_X - comet.startX) * progress
    comet.depth = RELAY_DEPTH * progress
    if (progress < 1) return true
    if (flight.relayShield > 0) {
      flight.relayShield--
      notify('relayHit', RELAY_X, 0, { depth: RELAY_DEPTH })
    }
    return false
  })
}

function spawnWave(flight, type, lanes, wave) {
  const { radius, speed, drift } = ROCK_TYPES[type]
  for (const lane of lanes) {
    const variant = (wave + lane) % 3
    flight.rocks.push({
      x: laneX(lane), startX: laneX(lane), depth: 0, radius: radius + (variant - 1) * 3, speed,
      drift: (lane % 2 ? 1 : -1) * drift, angle: (wave * 1.6 + lane) % (2 * Math.PI),
      spin: (lane % 2 ? 1 : -1) * (0.22 + variant * 0.16), variant,
    })
  }
}

function crossRock(flight, rock, notify) {
  const distance = Math.abs(rock.x - flight.player.x)
  const contact = rock.radius + SHIP_RADIUS
  if (distance <= contact) {
    if (flight.boost > 0) {
      flight.bonus += 110
      notify('break', rock.x, 110)
    } else if (flight.immunity === 0) {
      flight.shield--
      flight.chain = 0
      flight.immunity = 1.15
      notify('hit', flight.player.x)
    } else {
      return false
    }
    return true
  }
  if (distance <= contact + 44) {
    flight.grazes++
    flight.chain = Math.min(5, flight.chain + 1)
    const points = 60 + flight.chain * 15
    flight.bonus += points
    flight.charge = Math.min(100, flight.charge + 23)
    notify('graze', rock.x, points)
  }
  return false
}

function advanceBeacon(flight, previousTime, notify) {
  const { time, lane } = SECTORS[flight.sector].beacon
  if (flight.time < time - BEACON_APPROACH || flight.time > time + 0.55) {
    flight.beacon = null
    return
  }
  const x = laneX(lane)
  const depth = SHIP_DEPTH * (1 + (flight.time - time) / BEACON_APPROACH)
  if (previousTime < time && flight.time >= time) {
    if (Math.abs(flight.player.x - x) <= BEACON_RADIUS) {
      flight.beacons++
      flight.shield = Math.min(SHIELD_MAX, flight.shield + 1)
      flight.relayShield = Math.min(RELAY_MAX, flight.relayShield + 1)
      flight.charge = Math.min(100, flight.charge + 30)
      flight.bonus += 250
      notify('beacon', x, 250)
    } else {
      notify('miss', x)
    }
  }
  flight.beacon = { x, depth, radius: BEACON_RADIUS }
}

export function stepFlight(flight, input, dt, trial, notify) {
  const end = trial ? TRIAL_SECONDS : ROUTE_SECONDS
  const previousTime = flight.time
  flight.time = flight.endless ? flight.time + dt : Math.min(flight.time + dt, end)
  flight.boost = Math.max(0, flight.boost - dt)
  flight.immunity = Math.max(0, flight.immunity - dt)
  flight.cooldown = Math.max(0, flight.cooldown - dt)

  const speed = flight.boost > 0 ? 920 : 680
  const { player } = flight
  const velocity = input.target === null
    ? input.direction * speed
    : clamp((input.target - player.x) * 13, -speed, speed)
  player.velocity += (velocity - player.velocity) * (1 - Math.exp(-19 * dt))
  const x = player.x + player.velocity * dt
  player.x = clamp(x, 38, TRACK_WIDTH - 38)
  if (player.x !== x) player.velocity = 0

  const nextSector = SECTORS[flight.sector + 1]
  if (nextSector && flight.time >= nextSector.start) {
    flight.sector++
    notify('sector', player.x)
  }
  while (flight.wave < WAVES.length && flight.time >= WAVES[flight.wave][0]) {
    const [, type, lanes] = WAVES[flight.wave]
    spawnWave(flight, type, lanes, flight.wave)
    flight.wave++
  }
  if (flight.endless && flight.time >= flight.nextWave) {
    const wave = flight.endlessWave++
    const lanes = [0, 1, 2, 3, 4, 5, 6].filter(lane => (lane + wave * 2) % 7 < 3 + wave % 2)
    spawnWave(flight, wave % 3 === 1 ? 'heavy' : 'fast', lanes, wave)
    flight.nextWave += Math.max(0.95, 1.8 - wave * 0.025)
  }

  advanceThreats(flight, notify)
  if (input.firing && flight.relayShield > 0) firePulse(flight, notify)
  flight.rocks = flight.rocks.filter(rock => {
    const previousDepth = rock.depth
    rock.depth += rock.speed * dt
    rock.angle += rock.spin * dt
    rock.x = rock.startX + Math.sin(rock.depth / SHIP_DEPTH * 2.1) * rock.drift
    const crossing = previousDepth < SHIP_DEPTH && rock.depth >= SHIP_DEPTH
    return rock.depth < SHIP_DEPTH + 165 && !(crossing && crossRock(flight, rock, notify))
  })
  if (flight.shield > 0 && flight.relayShield > 0 && !flight.endless) advanceBeacon(flight, previousTime, notify)
  flight.score = Math.floor(flight.time * 12) + flight.bonus
  if (flight.shield <= 0 || flight.relayShield <= 0) {
    flight.loss = flight.relayShield <= 0 ? 'relay' : 'ship'
    flight.outcome = 'lost'
  } else if (!flight.endless && flight.time >= end) {
    flight.outcome = 'won'
  }
}
