const CUES = {
  launch: [[220, 330, .16, 0], [440, 660, .23, .08]],
  boost: [[94, 282, .25, 0, 'triangle'], [165, 495, .22, .04]],
  graze: [[660, 990, .12]],
  break: [[150, 60, .21, 0, 'triangle'], [440, 220, .14]],
  hit: [[132, 45, .28, 0, 'triangle'], [52, 37, .34]],
  pulse: [[510, 195, .12, 0, 'triangle'], [202, 126, .15]],
  intercept: [[206, 71, .24, 0, 'triangle'], [812, 438, .18], [654, 884, .19, .08]],
  relayHit: [[184, 85, .32, 0, 'triangle'], [140, 120, .23, .19]],
  beacon: [[392, 392, .24], [587, 587, .25, .09], [784, 880, .37, .18]],
  sector: [[150, 168, .26], [250, 290, .28, .14]],
  won: [[330, 330, .32], [440, 440, .32, .14], [587, 660, .48, .28]],
  lost: [[235, 170, .24], [145, 58, .39, .15, 'triangle']],
}

export function createAudio() {
  let context
  let master
  let engine
  let hum
  let enabled = false

  function toggle() {
    enabled = !enabled
    if (enabled) {
      try {
        if (!context) {
          const Audio = window.AudioContext || window.webkitAudioContext
          context = new Audio()
          master = context.createGain()
          master.gain.value = 0
          master.connect(context.createDynamicsCompressor()).connect(context.destination)
          engine = context.createOscillator()
          engine.type = 'sine'
          engine.frequency.value = 52
          hum = context.createGain()
          hum.gain.value = 0
          engine.connect(hum).connect(master)
          engine.start()
        }
        void context.resume().catch(() => {})
      } catch {
        // The game still plays when the device cannot start audio.
        enabled = false
      }
    }
    master?.gain.setTargetAtTime(enabled ? .72 : 0, context.currentTime, .022)
    return enabled
  }

  function flight(playing, boost = false) {
    if (!hum) return
    const now = context.currentTime
    hum.gain.setTargetAtTime(playing ? (boost ? .041 : .027) : 0, now, .11)
    engine.frequency.setTargetAtTime(boost ? 87 : 52, now, .09)
  }

  function play(name) {
    if (!enabled || !master || !CUES[name]) return
    const pitch = name === 'graze' || name === 'break' ? .97 + Math.random() * .06 : 1
    for (const [from, to, duration, delay = 0, type = 'sine'] of CUES[name]) {
      const start = context.currentTime + delay
      const oscillator = context.createOscillator()
      const envelope = context.createGain()
      oscillator.type = type
      oscillator.frequency.setValueAtTime(from * pitch, start)
      oscillator.frequency.exponentialRampToValueAtTime(to * pitch, start + duration)
      envelope.gain.setValueAtTime(.0001, start)
      envelope.gain.exponentialRampToValueAtTime(.13, start + .022)
      envelope.gain.exponentialRampToValueAtTime(.0001, start + duration)
      oscillator.connect(envelope).connect(master)
      oscillator.start(start)
      oscillator.stop(start + duration)
    }
  }

  return { toggle, flight, play }
}
