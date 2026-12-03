// 合成音效与配乐（五声音阶的笛声旋律加鼓点）。首次点击后解锁 AudioContext，之前的调用直接忽略。
export function createAudio() {
  let ctx = null, master = null, sfx = null, music = null, noise = null
  let musicOn = true, soundOn = true, beat = 0, nextBeat = 0, intensity = 0
  let lastSlash = 0, lastKill = 0, lastStone = 0, stoneStep = 0

  function unlock() {
    if (ctx) { if (ctx.state === 'suspended') ctx.resume(); return }
    const AC = window.AudioContext || window.webkitAudioContext
    if (!AC) return
    ctx = new AC()
    master = ctx.createGain(); master.gain.value = 0.8
    const comp = ctx.createDynamicsCompressor()
    comp.threshold.value = -16; comp.ratio.value = 4
    master.connect(comp).connect(ctx.destination)
    sfx = ctx.createGain(); sfx.gain.value = soundOn ? 1 : 0; sfx.connect(master)
    music = ctx.createGain(); music.gain.value = musicOn ? 0.38 : 0; music.connect(master)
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

  function tone({ at = ctx.currentTime, freq = 440, to = freq, dur = 0.2, gain = 0.2, type = 'sine', out = sfx, attack = 0.012 }) {
    const o = ctx.createOscillator(); o.type = type
    o.frequency.setValueAtTime(freq, at)
    if (to !== freq) o.frequency.exponentialRampToValueAtTime(Math.max(20, to), at + dur)
    const g = ctx.createGain()
    g.gain.setValueAtTime(0.0001, at)
    g.gain.exponentialRampToValueAtTime(gain, at + attack)
    g.gain.exponentialRampToValueAtTime(0.0001, at + dur)
    o.connect(g).connect(out)
    o.start(at); o.stop(at + dur + 0.05)
  }

  // 宫商角徵羽：D 调五声音阶。
  const SCALE = [293.7, 329.6, 370, 440, 493.9, 587.3, 659.3, 740, 880]
  const TUNE = [4, 3, 2, 3, 5, 4, 3, -1, 2, 3, 4, 6, 5, 4, 3, -1, 4, 5, 6, 5, 4, 3, 2, -1, 3, 2, 0, 1, 2, -1, -1, -1]

  return {
    unlock,
    set sound(on) { soundOn = on; if (sfx) sfx.gain.value = on ? 1 : 0 },
    get sound() { return soundOn },
    set music(on) { musicOn = on; if (music) music.gain.value = on ? 0.38 : 0 },
    get music() { return musicOn },
    get running() { return ok() },
    slash(hits) {
      if (!ok()) return
      const now = ctx.currentTime
      if (now - lastSlash < 0.07) return
      lastSlash = now
      burst({ dur: 0.09, gain: 0.12, type: 'highpass', freq: 3000 + Math.random() * 800, q: 0.6 })
      if (hits) tone({ freq: 520 + Math.random() * 60, to: 300, dur: 0.07, gain: 0.07, type: 'square' })
    },
    kill(big) {
      if (!ok()) return
      const now = ctx.currentTime
      if (!big && now - lastKill < 0.05) return
      lastKill = now
      burst({ dur: big ? 0.5 : 0.12, gain: big ? 0.45 : 0.16, type: 'lowpass', freq: big ? 500 : 900, q: 0.8 })
      tone({ freq: big ? 180 : 420, to: big ? 50 : 160, dur: big ? 0.5 : 0.1, gain: big ? 0.35 : 0.08, type: 'triangle' })
    },
    // 连续拾取时音高逐级上升，停顿后回落。
    stone() {
      if (!ok()) return
      const now = ctx.currentTime
      stoneStep = now - lastStone < 0.5 ? Math.min(SCALE.length - 1, stoneStep + 1) : 0
      lastStone = now
      tone({ freq: SCALE[stoneStep] * 2, dur: 0.12, gain: 0.08, type: 'sine' })
    },
    level() { if (ok()) [0, 2, 4, 6, 8].forEach((n, i) => tone({ at: ctx.currentTime + i * 0.06, freq: SCALE[n] * 2, dur: 0.25, gain: 0.12, type: 'triangle' })) },
    pick() { if (ok()) [4, 6, 8].forEach((n, i) => tone({ at: ctx.currentTime + i * 0.05, freq: SCALE[n] * 2, dur: 0.2, gain: 0.12, type: 'triangle' })) },
    hurt() {
      if (!ok()) return
      burst({ dur: 0.18, gain: 0.3, type: 'lowpass', freq: 600 })
      tone({ freq: 220, to: 110, dur: 0.18, gain: 0.15, type: 'sawtooth' })
    },
    station() { if (ok()) { tone({ freq: 140, to: 70, dur: 0.25, gain: 0.25, type: 'triangle' }); burst({ dur: 0.2, gain: 0.2, type: 'lowpass', freq: 400 }) } },
    warn() { if (ok()) { tone({ freq: 660, dur: 0.12, gain: 0.08, type: 'square' }); tone({ at: ctx.currentTime + 0.16, freq: 660, dur: 0.12, gain: 0.08, type: 'square' }) } },
    wave(boss) {
      if (!ok()) return
      const notes = boss ? [146.8, 146.8, 110, 146.8] : [293.7, 370, 440]
      notes.forEach((f, i) => tone({ at: ctx.currentTime + i * 0.14, freq: f, dur: 0.4, gain: boss ? 0.3 : 0.16, type: boss ? 'sawtooth' : 'triangle' }))
      if (boss) burst({ dur: 1.0, gain: 0.3, type: 'lowpass', freq: 200, decay: 1.0 })
    },
    cleared() { if (ok()) [3, 4, 6, 8].forEach((n, i) => tone({ at: ctx.currentTime + i * 0.09, freq: SCALE[n] * 2, dur: 0.3, gain: 0.13, type: 'triangle' })) },
    cabin() { if (ok()) { tone({ freq: 1400, dur: 0.5, gain: 0.06, type: 'sine' }); tone({ at: ctx.currentTime + 0.25, freq: 1760, dur: 0.6, gain: 0.05, type: 'sine' }) } },
    slam() { if (ok()) { tone({ freq: 70, to: 28, dur: 0.7, gain: 0.7 }); burst({ dur: 0.6, gain: 0.55, type: 'lowpass', freq: 380, q: 0.6, decay: 0.6 }) } },
    down() { if (ok()) [440, 370, 293.7].forEach((f, i) => tone({ at: ctx.currentTime + i * 0.12, freq: f, dur: 0.3, gain: 0.15, type: 'sawtooth' })) },
    won() { if (ok()) [0, 2, 4, 5, 6, 8, 6, 8].forEach((n, i) => tone({ at: ctx.currentTime + i * 0.12, freq: SCALE[n] * 2, dur: 0.36, gain: 0.16, type: 'triangle' })) },
    lost() { if (ok()) [440, 370, 329.6, 293.7].forEach((f, i) => tone({ at: ctx.currentTime + i * 0.22, freq: f, dur: 0.5, gain: 0.15, type: 'sawtooth' })) },
    // intensity 0 菜单，1 守站，2 首领战
    setIntensity(level) { intensity = level },
    update() {
      if (!ok() || !musicOn) return
      const bpm = intensity >= 2 ? 132 : 108
      const step = 60 / bpm / 2
      while (nextBeat < ctx.currentTime + 0.12) {
        const at = nextBeat, b = beat % 32
        const note = TUNE[b]
        if (note >= 0 && b % 2 === 0) tone({ at, freq: SCALE[note] * (intensity >= 2 ? 1 : 2), dur: step * 1.8, gain: intensity ? 0.07 : 0.05, type: 'triangle', out: music, attack: 0.04 })
        if (intensity > 0) {
          if (b % 4 === 0) tone({ at, freq: 110, to: 45, dur: 0.2, gain: 0.45, out: music })
          if (b % 8 === 4) burst({ at, dur: 0.12, gain: 0.18, freq: 1600, q: 0.6, out: music })
          if (b % 2 === 1) burst({ at, dur: 0.03, gain: 0.05, type: 'highpass', freq: 7000, out: music })
          if (b % 4 === 0) tone({ at, freq: [73.4, 73.4, 55, 65.4][Math.floor(b / 8)], dur: step * 3.5, gain: 0.1, type: 'sawtooth', out: music })
          if (intensity >= 2 && b % 2 === 0) burst({ at, dur: 0.06, gain: 0.1, type: 'lowpass', freq: 300, out: music })
        }
        nextBeat += step; beat++
      }
    },
  }
}
