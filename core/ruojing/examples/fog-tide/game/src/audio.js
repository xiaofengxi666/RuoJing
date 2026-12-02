// 合成音效与鼓点。首次点击后解锁 AudioContext，之前的调用直接忽略。
export function createAudio() {
  let ctx = null, master = null, sfx = null, music = null, noise = null
  let musicOn = true, soundOn = true, beat = 0, nextBeat = 0, intensity = 0
  let lastShot = 0

  function unlock() {
    if (ctx) { if (ctx.state === 'suspended') ctx.resume(); return }
    const AC = window.AudioContext || window.webkitAudioContext
    if (!AC) return
    ctx = new AC()
    master = ctx.createGain(); master.gain.value = 0.8
    const comp = ctx.createDynamicsCompressor()
    comp.threshold.value = -16; comp.ratio.value = 4
    master.connect(comp).connect(ctx.destination)
    sfx = ctx.createGain(); sfx.connect(master)
    music = ctx.createGain(); music.gain.value = 0.42; music.connect(master)
    const len = ctx.sampleRate
    noise = ctx.createBuffer(1, len, ctx.sampleRate)
    const data = noise.getChannelData(0)
    let s = 7
    for (let i = 0; i < len; i++) { s = (Math.imul(s, 1103515245) + 12345) >>> 0; data[i] = s / 2147483648 - 1 }
    nextBeat = ctx.currentTime + 0.1
  }

  const ok = () => ctx && ctx.state === 'running'

  function burst({ at = ctx.currentTime, dur = 0.1, gain = 0.3, type = 'bandpass', freq = 1800, q = 1, out = sfx, decay = dur }) {
    const src = ctx.createBufferSource()
    src.buffer = noise
    src.playbackRate.value = 0.7 + Math.random() * 0.6
    const f = ctx.createBiquadFilter(); f.type = type; f.frequency.value = freq; f.Q.value = q
    const g = ctx.createGain()
    g.gain.setValueAtTime(gain, at)
    g.gain.exponentialRampToValueAtTime(0.0008, at + decay)
    src.connect(f).connect(g).connect(out)
    src.start(at, Math.random() * 0.5, dur + 0.05)
  }

  function tone({ at = ctx.currentTime, freq = 440, to = freq, dur = 0.2, gain = 0.2, type = 'sine', out = sfx }) {
    const o = ctx.createOscillator(); o.type = type
    o.frequency.setValueAtTime(freq, at)
    if (to !== freq) o.frequency.exponentialRampToValueAtTime(Math.max(20, to), at + dur)
    const g = ctx.createGain()
    g.gain.setValueAtTime(0.0001, at)
    g.gain.exponentialRampToValueAtTime(gain, at + 0.012)
    g.gain.exponentialRampToValueAtTime(0.0001, at + dur)
    o.connect(g).connect(out)
    o.start(at); o.stop(at + dur + 0.05)
  }

  return {
    unlock,
    set sound(on) { soundOn = on; if (sfx) sfx.gain.value = on ? 1 : 0 },
    get sound() { return soundOn },
    set music(on) { musicOn = on; if (music) music.gain.value = on ? 0.42 : 0 },
    get music() { return musicOn },
    get running() { return ok() },
    pulse() {
      if (!ok() || !soundOn) return
      tone({ freq: 145, to: 580, dur: 0.22, gain: 0.16, type: 'triangle' })
      tone({ at: ctx.currentTime + 0.12, freq: 440, to: 880, dur: 0.18, gain: 0.09 })
    },
    shots(rate) {
      if (!ok() || !soundOn) return
      const now = ctx.currentTime
      const gap = Math.max(0.045, 0.16 - rate * 0.0004)
      if (now - lastShot < gap) return
      lastShot = now
      burst({ dur: 0.05, gain: 0.07 + Math.min(0.08, rate * 0.0002), type: 'highpass', freq: 2400, q: 0.7 })
      tone({ freq: 190, to: 80, dur: 0.05, gain: 0.05, type: 'square' })
    },
    gate(good, big) {
      if (!ok()) return
      const notes = good ? (big ? [523, 659, 784, 1047] : [523, 659, 784]) : [392, 311, 233]
      notes.forEach((f, i) => tone({ at: ctx.currentTime + i * 0.07, freq: f, dur: 0.22, gain: 0.16, type: good ? 'triangle' : 'sawtooth' }))
    },
    gateHit() { if (ok()) tone({ freq: 880 + Math.random() * 120, dur: 0.05, gain: 0.04, type: 'square' }) },
    splat(n) {
      if (!ok()) return
      burst({ dur: 0.12, gain: Math.min(0.22, 0.06 + n * 0.01), type: 'lowpass', freq: 700, q: 0.8 })
    },
    contact(n) {
      if (!ok()) return
      burst({ dur: 0.4, gain: 0.5, type: 'lowpass', freq: 500, q: 0.9, decay: 0.4 })
      tone({ freq: 140, to: 45, dur: 0.35, gain: 0.35, type: 'triangle' })
      if (n > 20) burst({ at: ctx.currentTime + 0.08, dur: 0.3, gain: 0.3, freq: 1200 })
    },
    slam(enraged) {
      if (!ok()) return
      tone({ freq: enraged ? 80 : 65, to: 28, dur: 0.7, gain: 0.7, type: 'sine' })
      burst({ dur: 0.6, gain: 0.55, type: 'lowpass', freq: 380, q: 0.6, decay: 0.6 })
    },
    pick() { if (ok()) [660, 880, 1320].forEach((f, i) => tone({ at: ctx.currentTime + i * 0.05, freq: f, dur: 0.18, gain: 0.12, type: 'triangle' })) },
    open() { if (ok()) tone({ freq: 300, to: 900, dur: 0.3, gain: 0.12, type: 'triangle' }) },
    won() {
      if (!ok()) return
      ;[523, 659, 784, 1047, 784, 1047, 1319].forEach((f, i) => tone({ at: ctx.currentTime + i * 0.11, freq: f, dur: 0.34, gain: 0.18, type: 'triangle' }))
    },
    lost() {
      if (!ok()) return
      ;[392, 349, 311, 233].forEach((f, i) => tone({ at: ctx.currentTime + i * 0.2, freq: f, dur: 0.45, gain: 0.16, type: 'sawtooth' }))
    },
    // intensity 0 菜单，1 行进，2 首领战
    setIntensity(level) { intensity = level },
    update() {
      if (!ok() || !musicOn) return
      const bpm = intensity >= 2 ? 148 : 124
      const step = 60 / bpm / 2
      nextBeat = Math.max(nextBeat, ctx.currentTime)
      while (nextBeat < ctx.currentTime + 0.12) {
        const at = nextBeat, b = beat % 16
        if (intensity > 0) {
          if (b % 4 === 0) tone({ at, freq: 120, to: 42, dur: 0.22, gain: 0.55, type: 'sine', out: music })
          if (b % 8 === 4) burst({ at, dur: 0.14, gain: 0.25, freq: 1800, q: 0.6, out: music })
          if (b % 2 === 1) burst({ at, dur: 0.03, gain: 0.07, type: 'highpass', freq: 7000, out: music })
          const bass = intensity >= 2 ? [55, 55, 65.4, 49] : [55, 55, 49, 61.7]
          if (b % 2 === 0) tone({ at, freq: bass[Math.floor(b / 4)], dur: step * 1.7, gain: 0.13, type: 'sawtooth', out: music })
        } else if (b % 8 === 0) tone({ at, freq: 110, dur: 0.9, gain: 0.08, type: 'triangle', out: music })
        nextBeat += step; beat++
      }
    },
  }
}
