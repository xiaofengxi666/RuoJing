import { useEffect, useRef, useState } from 'react'
import { api, errMsg } from '../../api'
import { useMeta } from '../../meta'
import type { Dimension, EngineId, GameQuality, PluginProjectType, Project } from '../../types'
import QualitySelector from '../home/QualitySelector'
import { selectableQuality } from '../../production-quality'
import CreationStageSelect from '../home/CreationStageSelect'
import type { CreationStage } from '../../types'
import Modal from '../shared/Modal'
import DirectoryField from '../shared/DirectoryField'

type Props = { onClose: () => void; onCreated: (p: Project) => void; initialMode?: 'create' | 'open' }

export default function NewProjectDialog({ onClose, onCreated, initialMode = 'create' }: Props) {
  const { engines, reloadMeta, settings } = useMeta()
  const [name, setName] = useState('')
  const [engineId, setEngineId] = useState<EngineId | ''>('')
  const [dimension, setDimension] = useState<Dimension>('2d')
  const [quality, setQuality] = useState<GameQuality>('high')
  const [description, setDescription] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [mode, setMode] = useState(initialMode)
  const [creationStage, setCreationStage] = useState<CreationStage>(initialMode === 'open' ? 'refine' : 'prototype')
  const [directory, setDirectory] = useState('')
  const [existingDirectory, setExistingDirectory] = useState('')
  const [locationInitialized, setLocationInitialized] = useState(false)
  const [types, setTypes] = useState<PluginProjectType[]>([])
  const [typeId, setTypeId] = useState('')
  const creationRequest = useRef({ payload: '', id: '' })
  const selectedType = mode === 'create' ? types.find(item => item.id === typeId) : undefined

  useEffect(() => {
    let active = true
    api.pluginProjectTypes().then(items => { if (active) setTypes(items) })
      .catch(reason => { if (active) setError(errMsg(reason)) })
    return () => { active = false }
  }, [])

  useEffect(() => {
    if (settings && !locationInitialized) {
      setDirectory(settings.creation.project_directory ?? '')
      setLocationInitialized(true)
    }
  }, [settings, locationInitialized])

  useEffect(reloadMeta, [reloadMeta])

  // Default to the first available engine once the list arrives.
  useEffect(() => {
    if (engineId || engines.length === 0 || !settings) return
    setEngineId(settings.creation.engine)
    setDimension(settings.creation.dimension)
    setQuality(selectableQuality(settings.creation.quality))
  }, [engines, engineId, settings])

  const engine = engines.find((e) => e.id === engineId)
  const dims: Dimension[] = engine?.dimensions ?? ['2d', '3d']

  useEffect(() => {
    if (!dims.includes(dimension)) setDimension(dims[0])
  }, [dims, dimension])

  const submit = async () => {
    if (busy || !name.trim() || !engineId || (mode === 'open' && !existingDirectory.trim())) return
    setBusy(true)
    setError(null)
    try {
      const details = {
        name: name.trim(),
        engine: engineId,
        dimension,
        creation_stage: creationStage,
        quality: ['web', 'dsl'].includes(engineId) ? quality : undefined,
        description: description.trim() || undefined,
      }
      const payload = { ...details, parent_directory: directory.trim(), plugin_type: selectedType?.id }
      if (selectedType && creationRequest.current.payload !== JSON.stringify(payload)) {
        creationRequest.current = { payload: JSON.stringify(payload), id: crypto.randomUUID() }
      }
      const p = mode === 'open'
        ? await api.openProject({ ...details, directory: existingDirectory.trim() })
        : await api.createProject({ ...payload, request_id: selectedType ? creationRequest.current.id : undefined })
      onCreated(p)
    } catch (e) {
      setError(errMsg(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Modal
      title={mode === 'open' ? '打开已有项目' : '新建项目'}
      onClose={() => { if (!busy) onClose() }}
      footer={
        <>
          <button className="btn" disabled={busy} onClick={onClose}>
            取消
          </button>
          <button className="btn primary" disabled={busy || !name.trim() || !engineId || !settings || (mode === 'open' && !existingDirectory.trim())} onClick={submit}>
            {busy ? '处理中…' : mode === 'open' ? '打开项目' : '创建'}
          </button>
        </>
      }
    >
      <div className="form">
        <div className="segmented project-dialog-mode" aria-label="项目来源">
          <button type="button" disabled={busy} aria-pressed={mode === 'create'} className={mode === 'create' ? 'active' : ''} onClick={() => { setMode('create'); setCreationStage('prototype'); setError(null) }}>新建项目</button>
          <button type="button" disabled={busy} aria-pressed={mode === 'open'} className={mode === 'open' ? 'active' : ''} onClick={() => { setMode('open'); setTypeId(''); setCreationStage('refine'); setError(null) }}>打开已有项目</button>
        </div>
        <label className="field">
          <span>项目名称</span>
          <input autoFocus maxLength={80} value={name} onChange={(e) => setName(e.target.value)} placeholder="例如：星海拾荒者" />
        </label>

        <DirectoryField label={mode === 'open' ? '已有工程文件夹' : '保存位置（父文件夹）'}
          value={mode === 'open' ? existingDirectory : directory} disabled={busy || !settings}
          onChange={value => {
            if (mode === 'open') {
              setExistingDirectory(value)
              if (!name.trim()) setName(value.replace(/[\\/]+$/, '').split(/[\\/]/).at(-1)?.slice(0, 80) ?? '')
            } else { setDirectory(value); setLocationInitialized(true) }
          }}
          hint={mode === 'open' ? (engineId === 'dsl' ? '选择直接包含 .rj 或 .rj.ts 源文件的工程根目录。' : '选择包含游戏入口的工程根目录。直接使用现有源码，不创建模板；请核对下方引擎。')
            : '已填入默认位置；可直接创建或更改。指定位置后会新建以项目命名的子文件夹，同名目录不会覆盖。留空使用应用管理的位置。'}/>

        {mode === 'create' && types.length > 0 && <label className="field">
          <span>项目类型</span>
          <select value={typeId} disabled={busy} onChange={event => {
            const id = event.target.value
            setTypeId(id)
            const type = types.find(item => item.id === id)
            if (type) { setEngineId(type.engine); setDimension(type.dimension) }
          }}>
            <option value="">标准引擎项目</option>
            {types.map(item => <option key={item.id} value={item.id}>{item.name} · {item.plugin_name}</option>)}
          </select>
        </label>}
        <div className="field">
          <span>游戏引擎</span>
          <div className="engine-grid">
            {engines.length === 0 && <div className="muted small">正在加载引擎列表…</div>}
            {engines.map((e) => (
              <button
                key={e.id}
                type="button"
                disabled={busy || !!selectedType}
                className={'engine-option' + (e.id === engineId ? ' active' : '') + (e.available ? '' : ' unavailable')}
                onClick={() => setEngineId(e.id)}
                title={e.detail}
              >
                <div className="engine-option-name">
                  {e.name}
                  <span className={'dot ' + (e.available ? 'ok' : 'bad')} />
                </div>
                <div className="engine-option-detail">{e.available ? e.detail || '可用' : e.detail || '未检测到'}</div>
                <div className="engine-option-dims">{e.dimensions.map((d) => d.toUpperCase()).join(' / ')}</div>
              </button>
            ))}
          </div>
          {engine && !engine.available && (
            <div className="hint warn">该引擎当前不可用，可在「设置 → 引擎路径」中配置后使用。</div>
          )}
        </div>

        <div className="field">
          <span>维度</span>
          <div className="segmented">
            {(['2d', '3d'] as Dimension[]).map((d) => (
              <button
                key={d}
                type="button"
                className={d === dimension ? 'active' : ''}
                disabled={busy || !!selectedType || !dims.includes(d)}
                onClick={() => setDimension(d)}
              >
                {d.toUpperCase()}
              </button>
            ))}
          </div>
        </div>

        <div className="field"><span>创作阶段</span><CreationStageSelect value={creationStage} onChange={setCreationStage} disabled={busy}/></div>
        {['web', 'dsl'].includes(engineId) && <div className="field"><span>制作质量</span><QualitySelector value={quality} onChange={setQuality} disabled={busy}/></div>}

        <label className="field">
          <span>项目描述（可选）</span>
          <textarea
            rows={3}
            maxLength={4000}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="简单描述玩法、风格、目标平台…"
          />
        </label>

        {error && <div className="error-box">{error}</div>}
      </div>
    </Modal>
  )
}
