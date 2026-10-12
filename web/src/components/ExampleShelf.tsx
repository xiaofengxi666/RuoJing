import { useEffect, useState } from 'react'
import { ArrowUpRight, LoaderCircle, Play } from 'lucide-react'
import { api, errMsg } from '../api'
import type { ExampleGame, Project } from '../types'
import { fmtPrice, useToast } from '../ui'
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
        <strong>示例游戏</strong>
        <span>·</span>
        <span>打开就能玩，带试玩版与商店配置</span>
      </div>
      <div className="example-grid">
        {examples.map((example) => (
          <article key={example.id} className="example-card" style={{ '--example-accent': example.accent } as React.CSSProperties}>
            <div className="example-cover" aria-hidden="true">{example.icon}</div>
            <div className="example-body">
              <strong>{example.name}</strong>
              <p>{example.summary}</p>
              <div className="example-meta">
                {example.tags.map((tag) => <span key={tag} className="example-tag">{tag}</span>)}
                <span className="example-price">完整版 {fmtPrice(example.price_cents)}</span>
              </div>
            </div>
            <button
              type="button"
              className="example-action"
              disabled={busy || creating !== null}
              onClick={() => void remix(example)}
              aria-label={`试玩并改造「${example.name}」`}
            >
              {creating === example.id ? <LoaderCircle size={15} className="spin" /> : <Play size={15} />}
              {creating === example.id ? '创建中…' : '试玩并改造'}
              <ArrowUpRight size={13} />
            </button>
          </article>
        ))}
      </div>
    </section>
  )
}
