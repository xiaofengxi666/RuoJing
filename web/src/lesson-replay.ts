import type { RecordedPlayEvent } from './types'

const codes: Record<string, string> = { U: 'ArrowUp', D: 'ArrowDown', L: 'ArrowLeft', R: 'ArrowRight', W: 'Space', Z: 'KeyZ' }

// Center each lane change within its beat. Rounding to the next 60 Hz
// frame can add <17 ms per beat, up to 167 ms over a ten-beat course.
export function routeSteps(route: string, beat: number) {
  const events: RecordedPlayEvent[] = [], checkpoints: number[] = []
  function key(code: string, t: number) {
    events.push({ code, t, duration_ms: 70, kind: 'key', x: 0, y: 0, selector: '' })
  }
  if (beat) key('Space', 100)
  for (const [i, input] of [...route].entries()) {
    if (beat) {
      if (input === 'S') key('Space', 100 + i * beat + Math.round(beat / 2))
      else if (input !== 'H') throw Error('换轨路线含非法输入。')
      checkpoints.push(100 + (i + 1) * beat + 190)
    } else {
      const code = codes[input] || (/^[1-9]$/.test(input) ? 'Digit' + input : '')
      if (!code) throw Error('路线含非法输入。')
      key(code, i * 300 + 100)
      checkpoints.push(i * 300 + 240)
    }
  }
  return { events, checkpoints }
}
