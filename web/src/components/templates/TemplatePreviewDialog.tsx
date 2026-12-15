import { useEffect, useRef, useState } from 'react'
import { CopyPlus, LoaderCircle, RefreshCw, SlidersHorizontal } from 'lucide-react'
import { errMsg } from '../../api'
import { templateApi, type GameTemplate, type TemplatePreview } from '../../template-api'
import type { Project } from '../../types'
import { useToast } from '../../ui'
import Modal from '../shared/Modal'
import GameTuningControls, { useTuningPreview } from '../project/GameTuningControls'
import TemplateChanges from './TemplateChanges'
import '../home/game-templates.css'
import './template-preview.css'

type Props = {
  template: GameTemplate
  homeRequest?: string
  onClose: () => void
  onRemix: () => void
  onCreated: (project: Project, prompt?: string) => void
}

export default function TemplatePreviewDialog(props: Props) {
  const { template, onClose, onRemix } = props
  const [preview, setPreview] = useState<TemplatePreview>()
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    let current = true
    setPreview(undefined)
    setError('')
    void templateApi.preview(template.id).then(result => {
      if (current) setPreview(result)
    }).catch(cause => { if (current) setError(errMsg(cause)) })
    return () => { current = false }
  }, [template.id, attempt])

  if (preview?.tuning) return <TunablePreview {...props} url={preview.url} tuning={preview.tuning} />

  return <Modal portal wide title={template.name} className="template-modal" onClose={onClose} footer={<>
    <span className="muted">试玩固定版本，不创建新项目。</span>
    <button type="button" className="primary" onClick={onRemix}><CopyPlus size={15} /> 做同款</button>
  </>}>
    <div className="template-preview">
      {preview ? <iframe src={preview.url} title={template.name + '模板试玩'}
        sandbox="allow-scripts allow-same-origin allow-pointer-lock" referrerPolicy="no-referrer"
        allow="autoplay; fullscreen; gamepad" allowFullScreen />
        : <p role="status">{error || '正在准备试玩…'}</p>}
    </div>
    <div className="template-action-row">
      <p className="muted">{template.controls ?? template.description}</p>
      <button type="button" className="text-button" onClick={() => setAttempt(n => n + 1)}><RefreshCw size={14} /> 重新加载</button>
    </div>
  </Modal>
}

function TunablePreview({ template, homeRequest, onClose, onCreated, url, tuning }: Props & {
  url: string; tuning: NonNullable<TemplatePreview['tuning']>
}) {
  const notify = useToast()
  const frame = useRef<HTMLIFrameElement>(null)
  const [name, setName] = useState(template.name + ' · 新作品')
  const [changes, setChanges] = useState('')
  const [theme, setTheme] = useState('')
  const [src, setSrc] = useState(url)
  const [attempt, setAttempt] = useState(0)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const controls = useTuningPreview({ ...tuning, frame, origin: new URL(src).origin, disabled: busy || loading })
  const { check, values, pending, setError } = controls
  const waiting = busy || loading || pending > 0
  const canSave = !waiting && !controls.disconnected && check.status === 'won' && !!name.trim()

  async function reload(nextTheme: string) {
    if (waiting) return
    setLoading(true)
    setError('')
    try {
      const next = await templateApi.preview(template.id, nextTheme)
      if (next.tuning?.source_revision !== tuning.source_revision) throw new Error('模板已更新，请重新打开试玩。')
      setTheme(nextTheme)
      setSrc(next.url)
      setAttempt(n => n + 1)
    } catch (cause) {
      setError(errMsg(cause))
      setLoading(false)
    }
  }

  async function create() {
    if (!canSave) return
    setBusy(true)
    setError('')
    try {
      const result = await templateApi.remix(template.id, {
        name: name.trim(), changes: changes.trim(), values: {}, include_skills: true,
        source_revision: tuning.source_revision, tuning: values, theme: theme || undefined,
      })
      notify(result.prompt ? '副本已保存，AI 改造要求已填入草稿。' : '副本已保存，可直接试玩。')
      onCreated(result.project, result.prompt)
    } catch (cause) {
      setError(errMsg(cause))
      setBusy(false)
    }
  }

  return <Modal portal wide title={template.name} className="template-modal live-template" onClose={() => { if (!busy) onClose() }}
    footer={<>
      <span className="muted">{check.status === 'unreachable' ? '可继续试验，调整到有解后即可保存。'
        : '仅保存到独立副本，原模板保持不变。'}</span>
      <button type="button" className="primary save-template-copy" disabled={!canSave} onClick={() => void create()}>
        {busy ? <LoaderCircle size={15} className="spin" /> : <CopyPlus size={15} />}保存为新项目
      </button>
    </>}>
    <div className="live-template-layout">
      <section className="live-template-play" aria-label="模板试玩">
        <div className="template-preview" data-template-id={template.id}>
          <iframe key={attempt} src={src} ref={frame} title={template.name + '模板试玩'}
            sandbox="allow-scripts allow-same-origin allow-pointer-lock" referrerPolicy="no-referrer"
            allow="autoplay; fullscreen; gamepad" allowFullScreen
            onLoad={() => { controls.preview(values, true); setLoading(false) }} />
        </div>
        <div className="template-action-row">
          <p className="muted">{template.controls ?? template.description}</p>
          <button type="button" className="text-button" disabled={waiting} onClick={() => void reload(theme)}>
            <RefreshCw size={14} /> 重新加载
          </button>
        </div>
      </section>
      <section className="live-template-options" aria-label="试玩调参" aria-busy={waiting}>
        <h3><SlidersHorizontal size={16} />边玩边调</h3>
        <GameTuningControls controls={controls} />
        {template.themes?.length && <div className="live-themes">
          <label>外观<select value={theme} disabled={waiting} onChange={e => void reload(e.target.value)}>
            <option value="">原版</option>
            {template.themes.map(t => <option value={t.id} key={t.id}>{t.name}</option>)}
          </select></label>
          <small>切换外观会重新开局，保留当前参数。</small>
        </div>}
        <div className="template-editor">
          <label>新项目名称<input maxLength={80} disabled={busy} value={name} onChange={e => setName(e.target.value)} /></label>
          <details>
            <summary>交给 AI 继续改造（可选）</summary>
            <TemplateChanges live homeRequest={homeRequest} value={changes} onChange={setChanges} disabled={busy} />
          </details>
        </div>
      </section>
    </div>
  </Modal>
}
