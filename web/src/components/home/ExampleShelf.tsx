import { useEffect, useState } from 'react'
import { CopyPlus, LoaderCircle, Play, RotateCw } from 'lucide-react'
import { api, errMsg } from '../../api'
import { templateApi, type GameTemplate } from '../../template-api'
import type { ExampleGame, Project } from '../../types'
import { useToast } from '../../ui'
import Modal from '../shared/Modal'
import TemplateCover from './TemplateCover'
import './example-shelf.css'

type ExampleShelfProps = {
  busy: boolean
  onCreated: (project: Project, prompt?: string) => void
}

type ShelfGame = Pick<ExampleGame, 'id' | 'name' | 'summary' | 'tags' | 'accent' | 'icon' | 'cover_url' | 'controls'> & { template?: GameTemplate }

// 首页试玩位：示例之外再放内置 3D 模板《风吟草甸》，《萌兽合成乐》排在它右边。
const LAST_EXAMPLE = 'merge-drop'
const MEADOW_TEMPLATE = 'tpl_00000000ead0'

const meadowGame = (template: GameTemplate): ShelfGame => ({
  id: template.id, name: template.name, template,
  summary: '沿着溪边和工坊的线索，用法术修好三处装置，让一封等了半个月的信飞过河。',
  tags: ['剧情', '探索', '3D'], accent: '#6fae5c', icon: '🌾',
  cover_url: template.cover_url, controls: template.controls,
})

/** 首页示例书架：一键复制内置示例为新项目，立刻试玩，再交给专家团改造。 */
export default function ExampleShelf({ busy, onCreated }: ExampleShelfProps) {
  const [examples, setExamples] = useState<ShelfGame[] | null>(null)
  const [error, setError] = useState('')
  const [creating, setCreating] = useState<string | null>(null)
  const [previewed, setPreviewed] = useState<ShelfGame | null>(null)
  const [previewUrl, setPreviewUrl] = useState('')
  const [previewError, setPreviewError] = useState('')
  const [previewAttempt, setPreviewAttempt] = useState(0)
  const notify = useToast()

  const load = async () => {
    setError('')
    try {
      const [list, meadow] = await Promise.all([
        api.examples(),
        templateApi.list().then(items => items.find(item => item.id === MEADOW_TEMPLATE) ?? null).catch(() => null),
      ])
      const games: ShelfGame[] = [...list].sort((a, b) =>
        Number(b.id === 'tile-stack') - Number(a.id === 'tile-stack') || Number(a.id === LAST_EXAMPLE) - Number(b.id === LAST_EXAMPLE))
      const last = games.findIndex(game => game.id === LAST_EXAMPLE)
      if (meadow) games.splice(last < 0 ? games.length : last, 0, meadowGame(meadow))
      setExamples(games)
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
    if (previewed) void (previewed.template ? templateApi.preview(previewed.id) : api.previewExample(previewed.id)).then(result => {
      if (current) setPreviewUrl(result.url)
    }).catch(error => { if (current) setPreviewError(errMsg(error)) })
    return () => { current = false }
  }, [previewed, previewAttempt])

  const remix = async (example: ShelfGame) => {
    setCreating(example.id)
    try {
      const { template } = example
      const { project, prompt } = template
        ? await templateApi.remix(template.id, {
          name: template.name, values: Object.fromEntries(template.customizations.map(item => [item.key, item.default_value])),
          changes: '', include_skills: true,
        })
        : { project: await api.remixExample(example.id), prompt: undefined }
      notify(`已从示例创建「${project.name}」，可以直接试玩，也可以让专家团接着改。`)
      onCreated(project, prompt || undefined)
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
      <header className="example-shelf-heading">
        <h2>先玩一局</h2>
        <p>免费试玩，无需配置模型</p>
      </header>
      <div className="example-grid">
        {examples.map((example) => (
          <article key={example.id} className="example-card" style={{ '--example-accent': example.accent } as React.CSSProperties}>
            <button type="button" className="example-cover example-play" onClick={() => setPreviewed(example)} aria-label={`立即试玩「${example.name}」`}>
              <span className="example-fallback" aria-hidden="true">{example.icon}</span>
              <TemplateCover path={example.cover_url} fallback={example.template ? undefined : `/example-covers/${encodeURIComponent(example.id)}.png`}/>
              <span className="example-play-label"><Play size={13} fill="currentColor" />立即试玩</span>
            </button>
            <div className="example-body">
              <h3>{example.name}</h3>
              <p>{example.summary}</p>
              <div className="example-actions">
                <span className="example-meta">{example.tags.join(' · ')}</span>
                <button
                  type="button"
                  className="example-action"
                  disabled={busy || creating !== null}
                  onClick={() => void remix(example)}
                  aria-label={`复制改造「${example.name}」`}
                >
                  {creating === example.id ? <LoaderCircle size={14} className="spin" /> : <CopyPlus size={14} />}
                  {creating === example.id ? '创建中…' : '复制改造'}
                </button>
              </div>
            </div>
          </article>
        ))}
      </div>
      {previewed && <Modal wide title={previewed.name} onClose={() => setPreviewed(null)} footer={<>
        <span className="muted">复制到我的项目后，即可修改这个游戏。</span>
        <button type="button" className="primary" disabled={busy || creating !== null} onClick={() => void remix(previewed)}><CopyPlus size={15}/>{creating ? '创建中…' : '复制这个游戏'}</button>
      </>}>
        <div className="example-preview">
          {previewUrl ? <iframe title={`${previewed.name}模板试玩`} src={previewUrl} sandbox="allow-scripts allow-same-origin allow-pointer-lock" referrerPolicy="no-referrer" allow="autoplay; fullscreen; gamepad" allowFullScreen/> : <p role="status">{previewError || '正在准备试玩…'}</p>}
        </div>
        <div className="example-preview-note"><p>{previewed.controls ?? previewed.summary}</p><button type="button" className="text-button" onClick={() => setPreviewAttempt(value => value + 1)}><RotateCw size={14}/>重新加载</button></div>
      </Modal>}
    </section>
  )
}
