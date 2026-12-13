import {createState, step} from './rules.js'
import config from './rules.json' with {type: 'json'}
import tuning from '../tuning.json' with {type: 'json'}

const byId = id => document.getElementById(id)
const settings = Object.fromEntries(tuning.parameters.map(item => [item.id, item.value]))
const seed = window.__ruojingSeed ?? Math.floor(Math.random() * 4294967296)
document.documentElement.style.setProperty('--rise', settings.rise_ms + 'ms')
let state = {...createState(seed, config), phase: 'menu'}

function render(message) {
  byId('stats').textContent = `堤防 ${state.lives} · 引流 ${state.score}`
  byId('stats').classList.toggle('danger', state.lives <= settings.warning)
  byId('westLevel').textContent = `西堤 ${state.west}`
  byId('eastLevel').textContent = `东堤 ${state.east}`
  byId('left').style.height = state.west * settings.bar_height + 'px'
  byId('right').style.height = state.east * settings.bar_height + 'px'
  const focus = state.phase === 'lost' ? state.turn - 1 : state.turn
  byId('forecast').innerHTML = state.waves.map(([west, east], index) =>
    `<div class="${index === focus ? 'now' : ''}">第 ${index + 1} 潮<strong>${west} / ${east}</strong></div>`).join('')
  byId('message').textContent = message
  byId('start').hidden = state.phase !== 'menu'
  byId('controls').hidden = state.phase !== 'playing'
  byId('restart').hidden = !['won', 'lost'].includes(state.phase)
}

function start() {
  state = createState(seed, config)
  render('每潮只能加固一岸，效果保留。每漏一股水，堤防减一。')
}

function build(bank) {
  const before = state.lives
  state = step(state, bank)
  const loss = before - state.lives
  if (loss) byId('stats').animate([{color:'#ff6945'}, {color:'inherit'}], settings.flash_ms)
  if (state.phase === 'lost') {
    const [west, east] = state.waves[state.turn - 1]
    const breach = [west > state.west && `西堤缺 ${west - state.west}`, east > state.east && `东堤缺 ${east - state.east}`]
    render(`第 ${state.turn} 潮堤防失守：${breach.filter(Boolean).join('，')}。重试时可提前加固。`)
  } else if (state.phase === 'won') render(`守住三潮！共引流 ${state.score} 股，堤防剩余 ${state.lives}。`)
  else render((loss ? `堤防 −${loss}。` : '全数引流。') + '下一潮已标亮，选择要加固的一岸。')
}

byId('start').onclick = byId('restart').onclick = start
byId('west').onclick = () => build('west')
byId('east').onclick = () => build('east')
window.__ruojingInspect = () => ({...state})
render('守住三潮，尽量多引流。开闸前先看两溪来水，选一岸永久加固。')
