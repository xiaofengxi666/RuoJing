import { useEffect, useState } from 'react'
import { ArrowUpRight, CopyPlus, LoaderCircle, Play, RotateCw } from 'lucide-react'
import { api, errMsg } from '../api'
import type { ExampleGame, Project } from '../types'
import { useToast } from '../ui'
import Modal from './Modal'
import './example-shelf.css'

type ExampleShelfProps = {
  busy: boolean
  onCreated: (project: Project) => void
}

/** 首页示例书架：一键复制内置示例为新项目，立刻试玩，再交给专家团改造。 */
export default function ExampleShelf({ busy, onCreated }: ExampleShelfProps) {
  const [examples, setExamples] = useState<ExampleGame[] | null>(null)
  const [error, setError] = useState('')
  const [creating, setCreating] = useState<string | null>(null)
  const [previewed, setPreviewed] = useState<ExampleGame | null>(null)
  const [previewUrl, setPreviewUrl] = useState('')
  const [previewError, setPreviewError] = useState('')
  const [previewAttempt, setPreviewAttempt] = useState(0)
  const notify = useToast()

  const load = async () => {
    setError('')
    try {
      setExamples(await api.examples())
    } catch (e) {
      setError(errMsg(e))
    }
  }

  useEffect(() => {
    void load()
  }, [])

  useEffect(() => {
    let current = true
    setPreviewUrl('')
    setPreviewError('')
    if (previewed) void api.previewExample(previewed.id).then(result => {
      if (current) setPreviewUrl(result.url)
    }).catch(error => { if (current) setPreviewError(errMsg(error)) })
    return () => { current = false }
  }, [previewed, previewAttempt])

  const remix = async (example: ExampleGame) => {
    setCreating(example.id)
    try {
      const project = await api.remixExample(example.id)
      notify(`已从示例创建「${project.name}」，可以直接试玩，也可以让专家团接着改。`)
      onCreated(project)
    } catch (e) {
      notify(errMsg(e))
    } finally {
      setCreating(null)
    }
  }

  if (error) {
    return (
      <section className="example-shelf" aria-label="示例游戏">
        <div className="example-shelf-error" role="alert">
          <span>示例加载失败：{error}</span>
          <button type="button" className="text-button" onClick={() => void load()}>重试</button>
        </div>
      </section>
    )
  }
  if (!examples?.length) return null

  return (
    <section className="example-shelf" aria-label="示例游戏">
      <div className="recent-heading">
        <strong>先玩一个，再改成你的</strong>
        <span>·</span>
        <span>免费试玩 · 无需配置模型</span>
      </div>
      <div className="example-grid">
        {examples.map((example) => (
          <article key={example.id} className="example-card" style={{ '--example-accent': example.accent } as React.CSSProperties}>
            <div className="example-cover" aria-hidden="true"><span>{example.icon}</span><img src={`/example-covers/${encodeURIComponent(example.id)}.png`} alt="" loading="lazy" onError={event => { event.currentTarget.hidden = true }}/></div>
            <div className="example-body">
              <strong>{example.name}</strong>
              <p>{example.summary}</p>
              <div className="example-meta">
                {example.tags.map((tag) => <span key={tag} className="example-tag">{tag}</span>)}
              </div>
            </div>
            <div className="example-actions">
            <button type="button" className="example-action example-play" onClick={() => setPreviewed(example)} aria-label={`立即试玩「${example.name}」`}><Play size={15}/>立即试玩</button>
            <button
              type="button"
              className="example-action"
              disabled={busy || creating !== null}
              onClick={() => void remix(example)}
              aria-label={`复制改造「${example.name}」`}
            >
              {creating === example.id ? <LoaderCircle size={15} className="spin" /> : <CopyPlus size={15} />}
              {creating === example.id ? '创建中…' : '复制改造'}
              <ArrowUpRight size={13} />
            </button>
            </div>
          </article>
        ))}
      </div>
      {previewed && <Modal wide title={previewed.name} onClose={() => setPreviewed(null)} footer={<>
        <span className="muted">试玩不创建项目；复制后可用自然语言继续修改。</span>
        <button type="button" className="primary" disabled={busy || creating !== null} onClick={() => void remix(previewed)}><CopyPlus size={15}/>{creating ? '创建中…' : '复制这个游戏'}</button>
      </>}>
        <div className="example-preview">
          {previewUrl ? <iframe title={`${previewed.name}模板试玩`} src={previewUrl} sandbox="allow-scripts allow-same-origin allow-pointer-lock" referrerPolicy="no-referrer" allow="autoplay; fullscreen; gamepad" allowFullScreen/> : <p role="status">{previewError || '正在准备试玩…'}</p>}
        </div>
        <div className="example-preview-note"><p>{previewed.summary}</p><button type="button" className="text-button" onClick={() => setPreviewAttempt(value => value + 1)}><RotateCw size={14}/>重新加载</button></div>
      </Modal>}
    </section>
  )
}
