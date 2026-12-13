import {createState, step} from './rules.js'
import config from './rules.json' with {type: 'json'}
import tuning from '../tuning.json' with {type: 'json'}

const byId = id => document.getElementById(id)
const names = {bay: '海湾', grove: '果林', depot: '车库', north: '北', south: '南'}
const settings = Object.fromEntries(tuning.parameters.map(item => [item.id, item.value]))
const seed = window.__ruojingSeed ?? Math.floor(Math.random() * 4294967296)
document.documentElement.style.setProperty('--ride', settings.ride_ms + 'ms')
document.documentElement.style.setProperty('--cargo', settings.cargo_px + 'px')
let state = {...createState(seed, config), phase: 'menu'}
let tickets = []

function render(message) {
  const {turn, stops, phase, score, goal} = state
  byId('stats').innerHTML = `<small>邮袋 / 目标</small>${score} / ${goal}`
  byId('train').style.transform = `translateX(${turn * 112}px)`
  byId('rule').textContent = state.mechanic === 'relay' ? `换轨少收 ${config.fee} 袋 · 离开车库时免费` : `手动道岔 · 每次换轨少收 ${config.fee} 袋`
  byId('schedule').innerHTML = stops.map((stop, index) => {
    const cost = !index ? '任选站台' : stop.fee ? `换轨 −${stop.fee}` : '换轨免费'
    return `<div class="${index === turn ? 'active' : index < turn ? 'taken' : ''}">
      <b>${index + 1} · ${names[stop.id]}</b><span>北 <strong>${stop.north}</strong></span>
      <span>南 <strong>${stop.south}</strong></span><small>${tickets[index] ?? cost}</small></div>`
  }).join('')
  byId('message').textContent = message
  byId('start').hidden = phase !== 'menu'
  byId('restart').hidden = !['won', 'lost'].includes(phase)
  byId('controls').hidden = phase !== 'playing'
  if (phase === 'playing') {
    for (const track of ['north', 'south']) {
      const gain = step(state, track).score - score
      byId(track).textContent = `${names[track]}站台　+${gain} 袋`
    }
  }
}

function start() {
  state = createState(seed, config)
  tickets = []
  render('先看后两站。眼前多收一袋，下一站换轨可能更亏。')
}

function choose(track) {
  const previous = state
  state = step(previous, track)
  const stop = previous.stops[previous.turn]
  const gained = state.score - previous.score
  const lost = stop[track] - gained
  tickets.push(`${names[track]} +${gained} 袋`)
  const receipt = `${names[stop.id]}收 ${gained} 袋${lost ? `（换轨少收 ${lost}）` : ''}。`
  if (state.phase === 'won') render(`准时抵达！送达 ${state.score} 袋。${receipt}`)
  else if (state.phase === 'lost') render(`还差 ${state.goal - state.score} 袋。试着提前选好下一站的轨道，少换一次。`)
  else render(receipt + `现走${names[track]}轨，下一站是${names[state.stops[state.turn].id]}。`)
  if (!matchMedia('(prefers-reduced-motion: reduce)').matches) {
    byId('stats').animate([{transform: `translateY(-${settings.lift_px}px)`}, {transform: 'none'}], settings.stamp_ms)
  }
}

byId('start').onclick = byId('restart').onclick = start
byId('north').onclick = () => choose('north')
byId('south').onclick = () => choose('south')
window.__ruojingInspect = () => ({...state})
render(`每站只能收一侧的邮件。三站收满 ${state.goal} 袋就能交差，越多越好。`)
