import { useEffect, useRef, useState } from 'react'
import { LoaderCircle, Volume2 } from 'lucide-react'
import { api, errMsg } from '../../api'
import type { Settings, SpeechProvider } from '../../types'
import { Field, Group, Secret } from './controls'

const providers: Record<SpeechProvider, string> = {
  fishaudio: 'Fish Audio', minimax: 'MiniMax', volcengine: '火山引擎', qwentts: 'Qwen-TTS（阿里云百炼）',
}

function SpeechPreview({ provider, saved }: { provider: SpeechProvider; saved: boolean }) {
  const [text, setText] = useState('欢迎来到若境。')
  const [url, setUrl] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const request = useRef<AbortController | null>(null)
  useEffect(() => () => request.current?.abort(), [])
  useEffect(() => () => { if (url) URL.revokeObjectURL(url) }, [url])
  const preview = async () => {
    const controller = new AbortController()
    request.current = controller
    setBusy(true); setError(''); setUrl('')
    try {
      const blob = await api.previewSpeech(text.trim(), provider, controller.signal)
      if (!controller.signal.aborted) setUrl(URL.createObjectURL(blob))
    } catch (reason) {
      if (!controller.signal.aborted) setError(errMsg(reason))
    } finally {
      if (!controller.signal.aborted) setBusy(false)
    }
  }
  return <Group title="试听" description={saved ? '使用已保存的音色生成一段语音，按服务商规则计费。' : '保存语音设置后即可试听。'}>
    <Field label="试听文本"><input maxLength={500} value={text} onChange={event => { setText(event.target.value); setUrl('') }} disabled={busy}/></Field>
    <div className="pref-test"><button type="button" className="btn" disabled={!saved || busy || !text.trim()} onClick={() => void preview()}>
      {busy ? <LoaderCircle className="spin" size={15}/> : <Volume2 size={15}/>}生成试听
    </button>{url && <audio controls src={url} aria-label="语音试听"/>}</div>
    {error && <p className="job-error" role="alert">{error}</p>}
  </Group>
}

export default function SpeechSettings({ value, saved, onChange }: {
  value: Settings['tts']; saved: boolean; onChange: (path: string, value: string) => void
}) {
  const provider = value.default
  const connection = value[provider]
  const set = (key: string, next: string) => onChange(`tts.${provider}.${key}`, next)
  return <>
    <Group title="语音服务">
      <Field label="默认服务商"><select value={provider} onChange={event => onChange('tts.default', event.target.value)}>
        {Object.entries(providers).map(([id, name]) => <option key={id} value={id}>{name}</option>)}
      </select></Field>
      <Field label="服务地址 Base URL" hint="填写服务根地址。"><input value={connection.base_url} onChange={event => set('base_url', event.target.value)}/></Field>
      <Field label={provider === 'volcengine' && value.volcengine.app_id ? 'Access Token' : 'API Key'}>
        <Secret value={connection.api_key} onChange={key => set('api_key', key)}/>
      </Field>
      <div className="pref-form-grid">
        {provider === 'volcengine' ? <>
          <Field label="App ID（旧版控制台）" hint="新版 API Key 可留空。"><input value={value.volcengine.app_id} onChange={event => set('app_id', event.target.value)}/></Field>
          <Field label="资源 ID"><input value={value.volcengine.resource_id} onChange={event => set('resource_id', event.target.value)}/></Field>
        </> : <Field label="语音模型"><input value={value[provider].model} onChange={event => set('model', event.target.value)}/></Field>}
        <Field label={provider === 'fishaudio' ? '音色 Reference ID' : '音色 ID'} hint={provider === 'fishaudio' ? '留空使用默认声音。' : undefined}>
          <input value={connection.voice} onChange={event => set('voice', event.target.value)}/>
        </Field>
      </div>
    </Group>
    <SpeechPreview key={provider + String(saved)} provider={provider} saved={saved}/>
  </>
}
