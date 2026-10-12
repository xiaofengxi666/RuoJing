// WebAudio 合成的简单音效；首次交互后才启动，失败时静音继续。
let context = null
let enabled = true

export function unlockAudio() {
  try {
    context = context || new (window.AudioContext || window.webkitAudioContext)()
    if (context.state === 'suspended') context.resume()
  } catch {
    context = null
  }
}

export function toggleSound() {
  enabled = !enabled
  return enabled
}

export function beep(frequency, duration = 0.08, type = 'square', volume = 0.06) {
  if (!enabled || !context) return
  try {
    const osc = context.createOscillator()
    const gain = context.createGain()
    osc.type = type
    osc.frequency.value = frequency
    gain.gain.setValueAtTime(volume, context.currentTime)
    gain.gain.exponentialRampToValueAtTime(0.0001, context.currentTime + duration)
    osc.connect(gain).connect(context.destination)
    osc.start()
    osc.stop(context.currentTime + duration)
  } catch {
    /* 音频不可用时忽略 */
  }
}
