// Web Speech is still prefixed in some browsers and is not included in lib.dom.
export type SpeechResult = { isFinal: boolean; 0: { transcript: string } }
export type SpeechResultEvent = { resultIndex: number; results: ArrayLike<SpeechResult> }
export type SpeechRecognitionClient = {
  lang: string
  continuous: boolean
  interimResults: boolean
  onstart: (() => void) | null
  onresult: ((event: SpeechResultEvent) => void) | null
  onerror: ((event: { error: string }) => void) | null
  onend: (() => void) | null
  start: () => void
  stop: () => void
  abort: () => void
}
type SpeechConstructor = new () => SpeechRecognitionClient

export function speechConstructor(): SpeechConstructor | undefined {
  if (typeof window === 'undefined') return undefined
  const host = window as Window & { SpeechRecognition?: SpeechConstructor; webkitSpeechRecognition?: SpeechConstructor }
  return host.SpeechRecognition ?? host.webkitSpeechRecognition
}

export function appendSpeech(value: string, transcript: string, maxLength: number) {
  const words = transcript.trim()
  if (!words) return { value, truncated: false }
  // Keep Latin words separate, without inserting spaces between Chinese phrases.
  const separator = /[a-z0-9]$/i.test(value) && /^[a-z0-9]/i.test(words) ? ' ' : ''
  const addition = separator + words
  const room = Math.max(0, maxLength - value.length)
  let clipped = addition.slice(0, room)
  // Do not leave half of an emoji at the length boundary.
  if (/[\uD800-\uDBFF]$/.test(clipped)) clipped = clipped.slice(0, -1)
  return { value: value + clipped, truncated: addition.length > room }
}

export function speechErrorText(error: string): string {
  const messages: Record<string, string> = {
    'not-allowed': '麦克风权限未获允许，请在浏览器或系统设置中允许麦克风后重试。',
    'service-not-allowed': '当前环境未开放语音识别服务，可使用系统听写（Windows：Win + H）。',
    'audio-capture': '未找到可用麦克风，请检查设备连接和系统麦克风设置。',
    network: '语音识别服务连接失败，请检查网络后重试，或使用系统听写。',
    'no-speech': '没有听到清晰的语音，请靠近麦克风后重试。',
    'language-not-supported': '当前语音服务不支持中文，请使用系统听写。',
    aborted: '语音输入已停止，已识别的文字会保留。',
  }
  return messages[error] ?? '语音识别暂时不可用，请重试或使用系统听写。'
}
