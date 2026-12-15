// Compile reachability for the three reviewed, deterministic, turn-based starters.
// Only load these bundled sources at build time. No user game runs on the API server.
// From the repo root: node core/scripts/build_template_tuning.mjs [--check]
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = fileURLToPath(new URL('../ruojing/', import.meta.url))
const output = join(root, 'tuning_guides')
const games = {
  '1003': {
    actions: ['left', 'ahead', 'right'],
    key: s => [s.lane, s.leg, s.lift, s.hits],
    easy: {wing_strength: 4, lift_goal: 3, gust_yield: 2, route_length: 5},
    hard: {wing_strength: 1, lift_goal: 6},
    weak: ['ahead', 'left', 'ahead', 'right', 'ahead', 'ahead'],
    progress: s => s.leg === 2 ? s.lift : null,
    observe: s => s.integrity,
  },
  '100d': {
    actions: ['west', 'middle', 'east', 'open-sluice'],
    // Diverted is a score, never an input to future moves. Fan order does not matter.
    key: s => [s.wave, s.damage, [...s.active].sort()],
    easy: {shield_limit: 5, fan_bonus: 1},
    hard: {surge: 1, shield_limit: 6},
    weak: Array(3).fill('open-sluice'),
    progress: (s, id) => s.wave === 2 && id === 'open-sluice' ? s.diverted : null,
    observe: s => s.shield,
  },
  '100e': {
    actions: ['left', 'right', 'up', 'down'],
    // Trail and number of slides only affect presentation. Costs are exact quarters.
    key: s => [s.at, s.spent],
    easy: {slide_limit: 20, long_slide_bonus: .5},
    hard: {slide_limit: 4, wall_cost: 1},
    weak: Array(12).fill(['right', 'left']).flat(),
    progress: s => s.slides === 1 ? s.position : null,
    observe: s => s.spent,
  },
}

function* combinations([head, ...rest], values = {}) {
  if (!head) { yield values; return }
  for (let x = head.min; x <= head.max; x += head.step)
    yield* combinations(rest, {...values, [head.id]: x})
}

// Exhaust the finite reachable states from a fresh game, stopping at the first ending.
function solve(game, {actions, key}) {
  const start = game.create()
  const seen = new Set([JSON.stringify(key(start))])
  const queue = [[start, []]]
  for (const [state, route] of queue) {
    for (const action of actions) {
      const next = game.step(state, action)
      if (next === state || next.phase === 'lost') continue
      if (next.phase === 'won') return [...route, action]
      const signature = JSON.stringify(key(next))
      if (!seen.has(signature)) {
        seen.add(signature)
        queue.push([next, [...route, action]])
      }
    }
  }
  return null
}

function replay(game, route) {
  let state = game.create()
  const results = []
  for (const id of route) {
    const next = game.step(state, id)
    if (next === state) return null
    state = next
    results.push({id, ...game.inspect(state)})
    if (state.phase === 'won' || state.phase === 'lost') return {phase: state.phase, results}
  }
  return null
}

async function compile(code, config) {
  const id = 'tpl_00000000' + code
  const dir = join(root, 'game_starters', id)
  const meta = JSON.parse(readFileSync(join(dir, 'template.json'), 'utf8'))
  assert.equal(id, meta.id)
  const hashes = {}
  function checked(name, entry = meta.files[name]) {
    let path = join(dir, 'game', name)
    if (name.startsWith('vendor/') && !existsSync(path)) path = join(root, 'engines', name)
    if (name === 'playtests/desktop.json') path = join(dir, name)
    const data = readFileSync(path, 'utf8').replaceAll('\r\n', '\n')
    const hash = text => createHash('sha256').update(text).digest('hex')
    assert.ok([hash(data), hash(data.replaceAll('\n', '\r\n'))].includes(entry.hash), name)
    return data
  }
  for (const name of ['index.html', 'src/main.js', 'vendor/ruojing-starters/game.js', 'vendor/ruojing-production.js'])
    hashes[name] = createHash('sha256').update(checked(name)).digest('hex')
  const parameters = JSON.parse(checked('tuning.json')).parameters
  const defaults = Object.fromEntries(parameters.map(p => [p.id, p.value]))
  const presets = [
    {name: '轻松', values: {...defaults, ...config.easy}},
    {name: '标准', values: defaults},
    {name: '挑战', values: {...defaults, ...config.hard}},
  ]
  const source = checked('src/main.js')
  const loader = /^import \{[^}]*\} from '\.\.\/vendor\/ruojing-starters\/game\.js';/
  assert.match(source, loader)
  const stub = 'export const settings = {}; export let game; const mount = g => {game=g}; const loadStarter = async () => ({tuning:settings,production:{}});'
  const {game, settings} = await import('data:text/javascript;base64,' + Buffer.from(source.replace(loader, stub)).toString('base64'))
  assert.ok(game.create && game.step && !game.tick)
  assert.deepEqual(Object.values(game.keys).sort(), [...config.actions].sort())
  const keys = Object.fromEntries(Object.entries(game.keys).map(([key, action]) => [action, key]))
  const original = JSON.parse(checked('playtests/desktop.json', meta.playtests.desktop))
    .steps.filter(step => step.action === 'key').map(step => game.keys[step.key])
  const rows = [null], choices = [], ids = new Map()
  const checkedPresets = new Set()
  for (const values of combinations(parameters)) {
    Object.assign(settings, values)
    const solution = solve(game, config)
    if (!solution) { choices.push(0); continue }
    // Preserve the original proof and capture labels wherever that route still wins.
    let win = replay(game, original)
    if (win?.phase !== 'won') {
      // Establish the original fan control assertion even if no fans are necessary.
      const prefix = code === '100d' && solution[0] !== 'west' ? ['west', 'west'] : []
      win = replay(game, [...prefix, ...solution])
    }
    assert.equal(win?.phase, 'won')
    assert.equal(win.results[0].id, original[0])
    const progress = win.results.map(s => config.progress(s, s.id)).filter(v => v != null)
    assert.equal(progress.length, 1)
    const weak = replay(game, config.weak)
    assert.ok(weak)
    const row = {
      actions: win.results.map(s => s.id), progress: progress[0],
      weak: weak.results.map(s => [s.id, config.observe(s)]), ending: weak.phase,
    }
    const signature = JSON.stringify(row)
    if (!ids.has(signature)) ids.set(signature, rows.push(row) - 1)
    choices.push(ids.get(signature))
    for (const preset of presets)
      if (JSON.stringify(preset.values) === JSON.stringify(values)) checkedPresets.add(preset.name)
  }
  assert.equal(checkedPresets.size, presets.length, id + ' invalid or unreachable preset')
  const data = {id, revision: meta.source.revision, hashes, parameters, presets, keys, rows, choices}
  const dest = join(output, id + '.json')
  const serialized = JSON.stringify(data) + '\n'
  if (process.argv.includes('--check')) {
    assert.ok(readFileSync(dest, 'utf8').replaceAll('\r\n', '\n') === serialized, id + ' guide needs rebuilding')
  } else {
    mkdirSync(output, {recursive: true})
    writeFileSync(dest, serialized)
  }
  console.log(id, meta.name, choices.length, 'combinations,', choices.filter(n => !n).length, 'unreachable,', rows.length - 1, 'routes with observations')
}

for (const [code, config] of Object.entries(games)) await compile(code, config)
