import { useEffect, useState } from 'react'
import { ArrowLeft, ArrowRight, Check, LoaderCircle, Moon, Monitor, Palette, Sparkles, Sun, Zap } from 'lucide-react'
import { api, errMsg } from '../api'
import type { ModelProtocol, Settings, SettingsPatch } from '../types'
import { modelPresets as presets, protocolHints, protocolOptions } from '../model-protocols'
import Modal from './Modal'
import { Field, Secret } from './settings/controls'
import './first-run-setup.css'

type Theme = Settings['appearance']['theme']

const themes: { id: Theme; name: string; icon: typeof Sun }[] = [
  { id: 'light', name: '浅色', icon: Sun },
  { id: 'dark', name: '深色', icon: Moon },
  { id: 'system', name: '跟随系统', icon: Monitor },
]

export default function FirstRunSetup({ settings, onSettingsSaved, onComplete }: {
  settings: Settings
  onSettingsSaved: (settings: Settings) => void
  onComplete: () => void
}) {
  const [step, setStep] = useState(0)
  const [baseUrl, setBaseUrl] = useState(settings.llm.base_url)
  const [protocol, setProtocol] = useState<ModelProtocol>(settings.llm.protocol ?? 'openai')
  const [apiKey, setApiKey] = useState(settings.llm.api_key)
  const [model, setModel] = useState(settings.llm.model)
  const [visionModel, setVisionModel] = useState(settings.llm.vision_model)
  const [theme, setTheme] = useState<Theme>(settings.appearance.theme)
  const [testing, setTesting] = useState(false)
  const [testResult, setTestResult] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    const root = document.documentElement
    const media = window.matchMedia('(prefers-color-scheme: dark)')
    const apply = () => { root.dataset.theme = theme === 'system' ? (media.matches ? 'dark' : 'light') : theme }
    apply()
    media.addEventListener('change', apply)
    return () => {
      media.removeEventListener('change', apply)
      root.dataset.theme = settings.appearance.theme === 'system' ? (media.matches ? 'dark' : 'light') : settings.appearance.theme
    }
  }, [settings.appearance.theme, theme])

  const selectPreset = (preset: typeof presets[number]) => {
    if (preset.base_url !== baseUrl) setApiKey('')
    setBaseUrl(preset.base_url)
    setProtocol(preset.protocol)
    setModel(preset.model)
    setVisionModel(preset.vision_model)
    setTestResult('')
  }

  const testConnection = async () => {
    setTesting(true)
    setTestResult('')
    setError('')
    try {
      const result = await api.testModel({ base_url: baseUrl, api_key: apiKey, model, protocol })
      setTestResult(`连接成功 · ${result.model} · ${result.latency_ms} ms`)
    } catch (cause) {
      setError(errMsg(cause))
    } finally {
      setTesting(false)
    }
  }

  const finish = async (save: boolean) => {
    setBusy(true)
    setError('')
    try {
      if (save) {
        const patch: SettingsPatch = {
          llm: { base_url: baseUrl, api_key: apiKey, model, protocol, vision_model: visionModel },
          appearance: { theme },
        }
        onSettingsSaved(await api.putSettings(patch))
      }
      await api.completeOnboarding()
      onComplete()
    } catch (cause) {
      setError(errMsg(cause))
    } finally {
      setBusy(false)
    }
  }

  return <Modal title="欢迎使用若境" className="first-run-modal" onClose={() => { if (!busy) void finish(false) }} footer={
    <div className="first-run-footer">
      <div>{step > 0 && <button className="btn" disabled={busy} onClick={() => { setStep(step - 1); setError('') }}><ArrowLeft size={15}/>上一步</button>}</div>
      <div className="first-run-footer-actions">
        <button className="btn first-run-skip" disabled={busy} onClick={() => void finish(false)}>跳过设置</button>
        {step < 2
          ? <button className="btn primary" onClick={() => { setStep(step + 1); setError('') }}><ArrowRight size={15}/>继续</button>
          : <button className="btn primary" disabled={busy} onClick={() => void finish(true)}>{busy ? <LoaderCircle size={15} className="spin"/> : <Check size={15}/>}保存并进入创作空间</button>}
      </div>
    </div>
  }>
    <div className="first-run-progress" role="list" aria-label={`第 ${step + 1} 步，共 3 步`}>
      {['欢迎', '模型与主题', '准备完成'].map((label, index) => <div className={index === step ? 'active' : index < step ? 'complete' : ''} key={label} role="listitem" aria-current={index === step ? 'step' : undefined}>
        <span>{index < step ? <Check size={13}/> : index + 1}</span>{label}
      </div>)}
    </div>

    {step === 0 && <section className="first-run-welcome">
      <img src="/logo.png" alt="若境" />
      <div><span className="first-run-eyebrow">RUOJING CREATIVE WORKSPACE</span><h2>让创意，成为现实</h2>
        <p>先连接你常用的 AI 模型，再选一个舒适的主题。稍后也可以在设置中调整。</p></div>
      <div className="first-run-welcome-points"><span><Zap size={16}/>模型连接</span><span><Palette size={16}/>工作空间主题</span><span><Sparkles size={16}/>即刻开始创作</span></div>
    </section>}

    {step === 1 && <div className="first-run-config">
      <section className="first-run-model-section">
        <div className="first-run-section-heading"><div><h2>连接模型</h2><p>选择服务商预设，或填写兼容服务的连接信息。</p></div></div>
        <div className="first-run-presets" aria-label="模型服务商">
          {presets.map(preset => <button type="button" key={preset.name} className={baseUrl === preset.base_url && protocol === preset.protocol ? 'active' : ''} aria-pressed={baseUrl === preset.base_url && protocol === preset.protocol} onClick={() => selectPreset(preset)}>{preset.name}</button>)}
        </div>
        <Field label="模型协议"><select value={protocol} onChange={event => { setProtocol(event.target.value as ModelProtocol); setTestResult('') }}>
          {protocolOptions.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
        </select></Field>
        <Field label="服务地址 Base URL" hint={protocolHints[protocol]}><input autoComplete="url" value={baseUrl} onChange={event => { if (event.target.value !== baseUrl) { setVisionModel(''); setApiKey('') } setBaseUrl(event.target.value); setTestResult('') }}/></Field>
        <Field label="API Key" hint="密钥保存在本机。Ollama 等本地服务可留空。"><Secret value={apiKey} onChange={setApiKey}/></Field>
        <Field label="主模型" hint="模型需支持工具调用。"><input autoComplete="off" value={model} onChange={event => { setModel(event.target.value); setTestResult('') }}/></Field>
        <div className="first-run-test"><button type="button" className="btn" disabled={testing || !baseUrl || !model} onClick={() => void testConnection()}>{testing ? <LoaderCircle size={15} className="spin"/> : <Zap size={15}/>}测试连接</button><span role="status">{testResult}</span></div>
      </section>
      <section className="first-run-theme-section">
        <div className="first-run-section-heading"><div><h2>选择主题</h2><p>选择适合你的工作空间外观。</p></div></div>
        <div className="first-run-themes" role="radiogroup" aria-label="工作空间主题">
          {themes.map(({ id, name, icon: Icon }) => <button type="button" role="radio" aria-checked={theme === id} className={theme === id ? 'active' : ''} key={id} onClick={() => setTheme(id)}>
            <span className={`theme-sample ${id}`}><i/><b/><b/></span><span><Icon size={15}/>{name}{theme === id && <Check size={14}/>}</span>
          </button>)}
        </div>
      </section>
    </div>}

    {step === 2 && <section className="first-run-ready">
      <span className="first-run-ready-icon"><Check size={25}/></span><div><h2>工作空间准备好了</h2><p>保存后即可开始创作。模型连接也可以稍后在「设置」中完成。</p></div>
      <dl><div><dt>模型</dt><dd>{model.trim() || '稍后配置'}</dd></div><div><dt>服务地址</dt><dd>{baseUrl.trim() || '稍后配置'}</dd></div><div><dt>主题</dt><dd>{themes.find(item => item.id === theme)?.name}</dd></div></dl>
    </section>}

    {error && <p className="first-run-error" role="alert">{error}</p>}
  </Modal>
}
