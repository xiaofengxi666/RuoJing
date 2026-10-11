import { useEffect, useState } from 'react'
import { api, errMsg } from '../api'
import { useMeta } from '../meta'
import type { Dimension, GameQuality, Project } from '../types'
import QualitySelector from './QualitySelector'
import Modal from './Modal'

type Props = { onClose: () => void; onCreated: (p: Project) => void }

export default function NewProjectDialog({ onClose, onCreated }: Props) {
  const { engines, reloadMeta, settings } = useMeta()
  const [name, setName] = useState('')
  const [engineId, setEngineId] = useState('')
  const [dimension, setDimension] = useState<Dimension>('2d')
  const [quality, setQuality] = useState<GameQuality>('high')
  const [description, setDescription] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(reloadMeta, [reloadMeta])

  // Default to the first available engine once the list arrives.
  useEffect(() => {
    if (engineId || engines.length === 0 || !settings) return
    setEngineId(settings.creation.engine)
    setDimension(settings.creation.dimension)
    setQuality(settings.creation.quality ?? 'high')
  }, [engines, engineId, settings])

  const engine = engines.find((e) => e.id === engineId)
  const dims: Dimension[] = engine?.dimensions ?? ['2d', '3d']

  useEffect(() => {
    if (!dims.includes(dimension)) setDimension(dims[0])
  }, [dims, dimension])

  const submit = async () => {
    if (busy || !name.trim() || !engineId) return
    setBusy(true)
    setError(null)
    try {
      const p = await api.createProject({
        name: name.trim(),
        engine: engineId,
        dimension,
        quality: engineId === 'web' ? quality : undefined,
        description: description.trim() || undefined,
      })
      onCreated(p)
    } catch (e) {
      setError(errMsg(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Modal
      title="新建项目"
      onClose={onClose}
      footer={
        <>
          <button className="btn" onClick={onClose}>
            取消
          </button>
          <button className="btn primary" disabled={busy || !name.trim() || !engineId} onClick={submit}>
            {busy ? '创建中…' : '创建'}
          </button>
        </>
      }
    >
      <div className="form">
        <label className="field">
          <span>项目名称</span>
          <input autoFocus maxLength={80} value={name} onChange={(e) => setName(e.target.value)} placeholder="例如：星海拾荒者" />
        </label>

        <div className="field">
          <span>游戏引擎</span>
          <div className="engine-grid">
            {engines.length === 0 && <div className="muted small">正在加载引擎列表…</div>}
            {engines.map((e) => (
              <button
                key={e.id}
                type="button"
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
                disabled={!dims.includes(d)}
                onClick={() => setDimension(d)}
              >
                {d.toUpperCase()}
              </button>
            ))}
          </div>
        </div>

        {engineId === 'web' && <div className="field"><span>制作质量</span><QualitySelector value={quality} onChange={setQuality} disabled={busy}/></div>}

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
