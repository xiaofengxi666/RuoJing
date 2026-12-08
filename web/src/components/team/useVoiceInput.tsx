import { useEffect, useId, useRef, useState, type Dispatch, type SetStateAction } from 'react'
import { LoaderCircle, Mic, Square, X } from 'lucide-react'
import { appendSpeech, speechConstructor, speechErrorText, type SpeechRecognitionClient } from '../../speech-input'
import './voice-input.css'

type Phase = 'idle' | 'starting' | 'listening' | 'stopping'

export function useVoiceInput({ onChange, disabled = false, maxLength = 8000 }: {
  onChange: Dispatch<SetStateAction<string>>
  disabled?: boolean
  maxLength?: number
}) {
  const [phase, setPhase] = useState<Phase>('idle')
  const [interim, setInterim] = useState('')
  const [notice, setNotice] = useState('')
  const [error, setError] = useState(false)
  const recognition = useRef<SpeechRecognitionClient | null>(null)
  const stopping = useRef(false)
  const watchdog = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  const latest = useRef({ onChange, disabled, maxLength })
  latest.current = { onChange, disabled, maxLength }
  const id = useId()
  const supported = !!speechConstructor()
  const active = phase !== 'idle'

  const release = () => {
    clearTimeout(watchdog.current)
    watchdog.current = undefined
    const client = recognition.current
    recognition.current = null
    stopping.current = false
    if (client) {
      client.onstart = client.onresult = client.onerror = client.onend = null
      try { client.abort() } catch { /* Already ended. */ }
    }
  }

  useEffect(() => {
    const pause = () => {
      if (recognition.current) {
        release(); setPhase('idle'); setInterim(''); setNotice('语音输入已停止，已识别的文字会保留。')
      }
    }
    const visibility = () => { if (document.hidden) pause() }
    document.addEventListener('visibilitychange', visibility)
    window.addEventListener('pagehide', pause)
    return () => {
      release()
      document.removeEventListener('visibilitychange', visibility)
      window.removeEventListener('pagehide', pause)
    }
  }, [])
  useEffect(() => {
    if (disabled && recognition.current) {
      release(); setPhase('idle'); setInterim(''); setNotice('语音输入已停止，已识别的文字会保留。')
    }
  }, [disabled])

  const toggle = () => {
    if (latest.current.disabled) return
    if (recognition.current) {
      if (stopping.current) return
      stopping.current = true
      setPhase('stopping')
      clearTimeout(watchdog.current)
      watchdog.current = setTimeout(() => {
        release(); setPhase('idle'); setInterim(''); setNotice('语音输入已停止，已识别的文字会保留。')
      }, 3000)
      try { recognition.current.stop() }
      catch { release(); setPhase('idle'); setInterim('') }
      return
    }
    const Constructor = speechConstructor()
    if (!Constructor) {
      setError(true); setNotice('当前环境未提供语音识别，可使用系统听写（Windows：Win + H）。')
      return
    }
    setNotice(''); setError(false); setInterim(''); setPhase('starting')
    let received = false
    const finalized = new Set<number>()
    try {
      const client = new Constructor()
      recognition.current = client
      client.lang = 'zh-CN'
      client.continuous = true
      client.interimResults = true
      const current = () => recognition.current === client && !latest.current.disabled
      client.onstart = () => {
        if (!current() || stopping.current) return
        clearTimeout(watchdog.current)
        setPhase(value => value === 'stopping' ? value : 'listening')
      }
      client.onresult = event => {
        if (!current()) return
        const partial: string[] = []
        const complete: string[] = []
        for (let index = 0; index < event.results.length; index++) {
          const result = event.results[index]
          if (!result.isFinal) partial.push(result[0].transcript)
          else if (!finalized.has(index)) {
            finalized.add(index)
            complete.push(result[0].transcript)
          }
        }
        setInterim(partial.join(''))
        if (complete.some(text => text.trim())) {
          received = true
          const limit = latest.current.maxLength
          latest.current.onChange(value => complete.reduce((text, part) => appendSpeech(text, part, limit).value, value))
        }
      }
      client.onerror = event => {
        if (!current()) return
        release(); setPhase('idle'); setInterim(''); setError(true); setNotice(speechErrorText(event.error))
      }
      client.onend = () => {
        if (!current()) return
        release(); setPhase('idle'); setInterim('')
        setNotice(received ? '语音文字已填入，可编辑后发送；超出字数上限的内容不会填入。' : '未识别到文字，请重试。')
      }
      watchdog.current = setTimeout(() => {
        if (!current()) return
        release(); setPhase('idle'); setInterim(''); setError(true)
        setNotice('语音服务启动超时，请检查麦克风权限后重试。')
      }, 15000)
      client.start()
    } catch {
      release(); setPhase('idle'); setError(true); setNotice('无法启动语音输入，请检查麦克风权限或使用系统听写。')
    }
  }

  const label = active ? '停止语音输入' : '开始语音输入'
  return {
    active,
    button: <button type="button" className={'voice-input-button' + (active ? ' listening' : '')}
      aria-label={label} aria-pressed={active} aria-describedby={active || notice ? id : undefined}
      title={supported ? label + '（中文）' : '当前环境不支持语音识别，点击查看替代方式'}
      disabled={disabled || phase === 'stopping'} onClick={toggle}>
      {phase === 'starting' || phase === 'stopping' ? <LoaderCircle size={18} className="spin"/> : active ? <Square size={16}/> : <Mic size={19}/>}
    </button>,
    feedback: (active || notice) && <div id={id} className={'voice-input-feedback' + (error ? ' error' : '')}>
      <span role={error ? 'alert' : 'status'} aria-live="polite">{active
        ? phase === 'starting' ? '正在启动麦克风，请允许语音输入…'
          : phase === 'stopping' ? '正在完成识别…'
            : interim ? `正在识别：${interim}` : '正在聆听…点击麦克风停止，识别完成后可编辑并发送。'
        : notice}</span>
      {!active && <button type="button" aria-label="关闭语音提示" onClick={() => setNotice('')}><X size={13}/></button>}
    </div>,
  }
}
