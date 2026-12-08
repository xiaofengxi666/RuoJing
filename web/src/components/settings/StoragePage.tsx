import { useConfirm } from '../shared/ConfirmDialog'
import { useCallback, useEffect, useRef, useState } from 'react'
import { HardDrive, Trash2, Database, FolderOpen, Archive, RefreshCw, CheckCircle2, AlertCircle } from 'lucide-react'
import { api, errMsg } from '../../api'
import type { StorageInfo } from '../../types'
import './storage.css'

const formatBytes = (bytes: number) => {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 ** 2) return `${(bytes / 1024).toFixed(1)} KB`
  if (bytes < 1024 ** 3) return `${(bytes / 1024 ** 2).toFixed(1)} MB`
  return `${(bytes / 1024 ** 3).toFixed(2)} GB`
}

export default function StoragePage() {
  const confirm = useConfirm()
  const [storage, setStorage] = useState<StorageInfo | null>(null)
  const [loading, setLoading] = useState(true)
  const [cleaning, setCleaning] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const generation = useRef(0)

  const loadStorage = useCallback(async () => {
    const id = ++generation.current
    setLoading(true)
    setError('')
    try {
      const data = await api.getStorage()
      if (id === generation.current) setStorage(data)
    } catch (e) {
      if (id === generation.current) setError(errMsg(e))
    } finally {
      if (id === generation.current) setLoading(false)
    }
  }, [])

  useEffect(() => {
    void loadStorage()
    return () => { generation.current++ }
  }, [loadStorage])

  const handleCleanCache = async () => {
    if (cleaning || loading || !storage?.cache_bytes) return
    if (!await confirm(`清理 ${formatBytes(storage.cache_bytes)} 应用缓存？仅清理数据目录下的 cache 文件夹，保留项目、资源、运行记录和设置。`)) return
    setCleaning(true)
    setError('')
    setNotice('')
    try {
      const result = await api.cleanCache()
      const remaining = result.skipped_entries + result.failed_entries
      setNotice(`已清理 ${formatBytes(result.cleaned_bytes)} 缓存。${remaining ? `另有 ${remaining} 项因链接或访问限制未清理。` : ''}`)
      await loadStorage()
    } catch (e) {
      setError(errMsg(e))
    } finally {
      setCleaning(false)
    }
  }

  const usagePercent = storage && storage.total_bytes > 0
    ? Math.min(100, Math.max(0, storage.used_bytes / storage.total_bytes * 100)) : 0
  const usageLabel = usagePercent > 0 && usagePercent < 0.1 ? '< 0.1%' : `${usagePercent.toFixed(1)}%`

  return (
    <section className="storage-page" aria-label="存储管理">
      {error && (
        <div className="storage-message is-error" role="alert">
          <AlertCircle size={18} />
          <span>{error}</span>
          <button className="btn" onClick={() => void loadStorage()} disabled={loading || cleaning}>重试</button>
        </div>
      )}
      {notice && <div className="storage-message is-success" role="status"><CheckCircle2 size={18} /><span>{notice}</span></div>}

      {!storage && loading && (
        <div className="page-card empty-state" role="status">
          <RefreshCw className="spin" size={32} />
          <p>正在统计存储占用...</p>
        </div>
      )}

      {storage && <div className="page-card" aria-busy={loading || cleaning}>
        <div className="storage-overview">
          <div className="storage-stat">
            <HardDrive size={40} />
            <div>
              <h3>磁盘总容量</h3>
              <p className="stat-value">{formatBytes(storage.total_bytes)}</p>
              <p className="stat-detail">数据目录所在磁盘</p>
            </div>
          </div>

          <div className="storage-stat">
            <Database size={40} />
            <div>
              <h3>若境数据占用</h3>
              <p className="stat-value">{formatBytes(storage.used_bytes)}</p>
              <p className="stat-detail">占磁盘容量 {usageLabel}</p>
            </div>
          </div>

          <div className="storage-stat">
            <FolderOpen size={40} />
            <div>
              <h3>磁盘可用空间</h3>
              <p className="stat-value">{formatBytes(storage.available_bytes)}</p>
            </div>
          </div>
        </div>

        <div className="storage-bar" role="progressbar" aria-label="若境占磁盘容量比例" aria-valuemin={0} aria-valuemax={100} aria-valuenow={usagePercent} aria-valuetext={usageLabel}>
          <div className="storage-bar-fill" style={{ width: `${usagePercent}%` }} />
        </div>

        <div className="storage-data-path"><span>数据目录</span><code>{storage.data_path}</code></div>
        <p className="storage-hint">仅统计若境数据目录；自选文件夹中的工程源码不计入此处，清理缓存也不会删除这些源码。</p>
        {storage.skipped_entries > 0 && <p className="storage-hint">统计已跳过 {storage.skipped_entries} 项链接或不可访问内容，占用为当前可读取的数据。</p>}

        <div className="storage-breakdown">
          <h3>存储分布</h3>
          <div className="breakdown-list">
            <div className="breakdown-item">
              <span>项目文件与运行记录</span>
              <span>{formatBytes(storage.project_bytes)}</span>
            </div>
            <div className="breakdown-item">
              <span>生成的图片、模型等资源</span>
              <span>{formatBytes(storage.asset_bytes)}</span>
            </div>
            <div className="breakdown-item">
              <span>应用缓存</span>
              <span>{formatBytes(storage.cache_bytes)}</span>
            </div>
            <div className="breakdown-item">
              <span>设置、能力库与其他数据</span>
              <span>{formatBytes(storage.other_bytes)}</span>
            </div>
          </div>
        </div>

        <div className="project-usage">
          <h3>项目占用</h3>
          {storage.usage_by_project.length > 0 ? (
            <div className="usage-list">
              {storage.usage_by_project.map((p) => (
                <div key={p.project_id} className="usage-item">
                  <Archive size={20} />
                  <span className="project-name">{p.name}</span>
                  <span className="project-size">{formatBytes(p.bytes)}</span>
                </div>
              ))}
            </div>
          ) : <p className="storage-hint">暂无项目数据，创建项目后可在这里查看各项目占用。</p>}
        </div>

        <div className="storage-actions">
          <p className="storage-hint">仅清理应用缓存。项目、资源、运行记录、设置及引擎缓存均保留。</p>
          <button className="btn" onClick={() => void handleCleanCache()} disabled={cleaning || loading || storage.cache_bytes === 0}>
            {cleaning ? <RefreshCw className="spin" size={16} /> : <Trash2 size={16} />}
            {cleaning ? '清理中...' : '清理缓存'}
          </button>
          <button className="btn" onClick={() => void loadStorage()} disabled={loading || cleaning}>
            <RefreshCw className={loading ? 'spin' : ''} size={16} />
            {loading ? '统计中...' : '刷新'}
          </button>
        </div>
      </div>}
    </section>
  )
}
