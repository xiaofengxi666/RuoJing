import { useState } from 'react'
import { Check, LoaderCircle, Zap } from 'lucide-react'
import { api, errMsg } from '../../api'
import { modelConnectionReady, useMeta } from '../../meta'
import type { ModelProtocol, Settings } from '../../types'
import { modelPresets, protocolHints, protocolOptions } from '../../model-protocols'
import Modal from '../shared/Modal'
import { CloudLoginForm } from '../settings/CloudModelSettings'
import { Field, Secret } from '../settings/controls'
import './first-run-setup.css'

export default function FirstRunSetup({ settings, onSettingsSaved, onComplete, onClose }: {
  settings: Settings
  onSettingsSaved: (settings: Settings) => void
  onComplete: () => void
  onClose: () => void
}) {
  const { cloudModel, setCloudModel } = useMeta()
  const [source, setSource] = useState<'cloud' | 'custom' | null>(null)
  const useCloud = (source ?? (cloudModel?.enabled ? 'cloud' : 'custom')) === 'cloud'
  const [baseUrl, setBaseUrl] = useState(settings.llm.base_url)
  const [protocol, setProtocol] = useState<ModelProtocol>(settings.llm.protocol ?? 'openai')
  const [apiKey, setApiKey] = useState(settings.llm.api_key)
  const [model, setModel] = useState(settings.llm.model)
  const [visionModel, setVisionModel] = useState(settings.llm.vision_model)
  const [testing, setTesting] = useState(false)
  const [testResult, setTestResult] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const connection = { base_url: baseUrl.trim(), api_key: apiKey.trim(), model: model.trim(), protocol }
  const valid = modelConnectionReady(connection)

  const selectPreset = (preset: typeof modelPresets[number]) => {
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
      const result = await api.testModel(connection)
      setTestResult('连接成功 · ' + result.model + ' · ' + result.latency_ms + ' ms')
    } catch (cause) {
      setError(errMsg(cause))
    } finally {
      setTesting(false)
    }
  }

  const save = async () => {
    if (!valid || busy || testing) return
    setBusy(true)
    setError('')
    try {
      const saved = await api.putSettings({ llm: { ...connection, vision_model: visionModel } })
      onSettingsSaved(saved)
      if (cloudModel?.active) setCloudModel(await api.cloudModelActive(false))
      await api.completeOnboarding()
      onComplete()
    } catch (cause) {
      setError(errMsg(cause))
    } finally {
      setBusy(false)
    }
  }

  const finishCloudSetup = async () => {
    await api.completeOnboarding()
    onComplete()
  }

  const enableCloud = async () => {
    setBusy(true)
    setError('')
    try {
      setCloudModel(await api.cloudModelActive(true))
      await finishCloudSetup()
    } catch (cause) {
      setError(errMsg(cause))
    } finally {
      setBusy(false)
    }
  }

  return <Modal title="连接创作模型" className="first-run-modal" onClose={() => { if (!busy) onClose() }} footer={<>
    <button type="button" className="secondary" disabled={busy} onClick={onClose}>稍后设置</button>
    {!useCloud && <button type="button" className="primary" disabled={!valid || busy || testing} onClick={() => void save()}>
      {busy ? <LoaderCircle size={15} className="spin"/> : <Check size={15}/>}保存连接
    </button>}
  </>}>
    {cloudModel?.enabled && <div className="first-run-presets cloud-model-sources" aria-label="创作模型来源">
      <button type="button" className={useCloud ? 'active' : ''} aria-pressed={useCloud} onClick={() => setSource('cloud')}>若境云模型</button>
      <button type="button" className={!useCloud ? 'active' : ''} aria-pressed={!useCloud} onClick={() => setSource('custom')}>自带模型</button>
    </div>}
    {useCloud ? <>
      <p className="muted">登录后可使用华为云模型，按调用用量扣除若境积分。</p>
      {cloudModel?.signed_in ? <button type="button" className="primary" disabled={busy} onClick={() => void enableCloud()}>使用若境云模型</button>
        : <CloudLoginForm onSignedIn={async status => { setCloudModel(status); await finishCloudSetup() }}/>}
    </> : <fieldset className="first-run-model-section" disabled={busy || testing}>
      <p className="muted">创作需求和附件会保留在输入框。保存模型连接后即可发送。</p>
      <div className="first-run-presets" aria-label="模型服务商">
        {modelPresets.map(preset => <button type="button" key={preset.name} className={baseUrl === preset.base_url && protocol === preset.protocol ? 'active' : ''} aria-pressed={baseUrl === preset.base_url && protocol === preset.protocol} onClick={() => selectPreset(preset)}>{preset.name}</button>)}
      </div>
      <Field label="模型协议"><select value={protocol} onChange={event => { setProtocol(event.target.value as ModelProtocol); setTestResult('') }}>
        {protocolOptions.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
      </select></Field>
      <Field label="服务地址 Base URL" hint={protocolHints[protocol]}><input autoComplete="url" value={baseUrl} onChange={event => { setVisionModel(''); setApiKey(''); setBaseUrl(event.target.value); setTestResult('') }}/></Field>
      <Field label="API Key" hint="密钥保存在本机。Ollama 等本地服务可留空。"><Secret value={apiKey} onChange={value => { setApiKey(value); setTestResult('') }}/></Field>
      <Field label="主模型" hint="模型需支持工具调用。"><input autoComplete="off" value={model} onChange={event => { setModel(event.target.value); setTestResult('') }}/></Field>
      <div className="first-run-test"><button type="button" className="secondary" disabled={!valid || testing} onClick={() => void testConnection()}>{testing ? <LoaderCircle size={15} className="spin"/> : <Zap size={15}/>}测试连接</button><span role="status">{testResult}</span></div>
    </fieldset>}
    {error && <p className="first-run-error" role="alert">{error}</p>}
  </Modal>
}
