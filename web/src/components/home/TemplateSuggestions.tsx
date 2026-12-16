import { lazy, Suspense, useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { Play, Undo2 } from 'lucide-react'
import { api, errMsg } from '../../api'
import { templateApi, type CreationPlan, type GameTemplate, type TemplateSuggestion } from '../../template-api'
import type { Dimension, GameComponent, Project } from '../../types'
import Modal from '../shared/Modal'
import TemplatePreviewDialog from '../templates/TemplatePreviewDialog'
import { RemixDialog } from './TemplateShelf'
import './template-suggestions.css'

const ComponentDemo = lazy(() => import('../project/ComponentDemo'))
const fromScratch = '从零制作游戏，不使用现成模板。\n'
const noComponents = '\n不使用内置组件。'
const selectedStart = /^以内置(?:示例|模板)《[^》\n]+》（[a-z0-9_-]+）为起点制作游戏。\n/

export default function TemplateSuggestions({ prompt, dimension, busy, autoComponents, freeCreation, onChoose, onCreated }: {
  prompt: string
  dimension: Dimension
  busy: boolean
  autoComponents: boolean
  freeCreation: boolean
  onChoose: (next: string) => void
  onCreated: (project: Project, prompt?: string) => void
}) {
  const [result, setResult] = useState<{ prompt: string; dimension: Dimension; plan: CreationPlan }>()
  const [preview, setPreview] = useState<GameTemplate>()
  const [demo, setDemo] = useState<{ current: GameComponent; choices: GameComponent[] }>()
  const [remix, setRemix] = useState<GameTemplate>()
  const [example, setExample] = useState<{ item: TemplateSuggestion; url: string }>()
  const [opening, setOpening] = useState(false)
  const [error, setError] = useState('')
  const original = prompt.startsWith(fromScratch)
  const selected = selectedStart.test(prompt)
  const request = original ? prompt.slice(fromScratch.length) : prompt.replace(selectedStart, '')

  useEffect(() => {
    setError('')
    if (!prompt.trim() || original) return
    let current = true
    const timer = window.setTimeout(() => {
      void templateApi.creationPlan(prompt, dimension).then(plan => {
        if (current) setResult({ prompt, dimension, plan })
      }).catch(() => { if (current) setResult(undefined) })
    }, 250)
    return () => { current = false; clearTimeout(timer) }
  }, [prompt, dimension, original])

  const plan = result?.prompt === prompt && result.dimension === dimension ? result.plan : undefined
  const items = plan?.templates ?? []
  const kits = autoComponents && !(freeCreation && plan?.free_creation_eligible) ? plan?.components ?? [] : []
  const skipped = prompt.endsWith(noComponents)
  if (!items.length && !kits.length && !skipped && !original && !selected && !preview && !example && !remix) return null

  const choose = (item: TemplateSuggestion) => {
    const kind = item.example ? '示例' : '模板'
    const next = '以内置' + kind + '《' + item.name + '》（' + item.id + '）为起点制作游戏。\n' + request
    if (next.length > 8000) { setError('请先缩短需求，留出填写模板名称的空间。'); return }
    setExample(undefined)
    onChoose(next)
  }
  const open = async (item: TemplateSuggestion) => {
    setOpening(true)
    setError('')
    try {
      if (item.example) {
        const { url } = await api.previewExample(item.id)
        setExample({ item, url })
      } else setPreview(await templateApi.get(item.id))
    } catch (cause) { setError(errMsg(cause)) }
    finally { setOpening(false) }
  }
  const tryComponent = async (id: string) => {
    setOpening(true)
    setError('')
    try {
      // Load the bundled artwork only when a creator asks to try a component.
      const catalog = await api.gameComponents()
      const choices = kits.flatMap(kit => catalog.filter(item =>
        item.id === kit.id && item.version === kit.version && item.preview))
      const current = choices.find(item => item.id === id)
      if (!current) throw new Error('组件版本已变化，请重新匹配。')
      setDemo({ current, choices })
    } catch (cause) { setError(errMsg(cause)) }
    finally { setOpening(false) }
  }
  return <>
    <div className="template-suggestions" aria-label="模板匹配" role="region">
      {original && <span>从零制作 · 不使用内置模板</span>}
      {items.map(item => <div className="template-suggestion" key={item.id}>
        <span>{item.matched ? '已匹配' : '相似玩法'} · {item.example ? '示例' : '模板'}<strong>《{item.name}》</strong></span>
        <button type="button" className="text-button" disabled={busy || opening} onClick={() => void open(item)}
          aria-label={'预览推荐《' + item.name + '》'}><Play size={13} />试玩</button>
        {!item.matched && <button type="button" disabled={busy || opening} className="text-button choose-template"
          onClick={() => choose(item)}>用它开始</button>}
      </div>)}
      {!!kits.length && <div className="template-suggestion" aria-label="匹配的游戏组件">
        <span>推荐组件</span>
        {kits.map(kit => <button type="button" className="text-button try-component" key={kit.id}
          title={kit.family + ' · ' + kit.reason} aria-label={'试用' + kit.name} disabled={busy || opening}
          onClick={() => void tryComponent(kit.id)}><Play size={13}/><strong>{kit.name}</strong></button>)}
        <button type="button" className="text-button skip-components" disabled={busy || prompt.length + noComponents.length > 8000}
          onClick={() => onChoose(prompt + noComponents)}>不用组件</button>
      </div>}
      {skipped && !original && <button type="button" className="text-button restore-components" disabled={busy}
        onClick={() => onChoose(prompt.slice(0, -noComponents.length))}><Undo2 size={13}/>恢复组件匹配</button>}
      {!original && items.some(item => item.matched) && <button type="button" className="text-button use-original"
        disabled={busy || request.length + fromScratch.length > 8000} onClick={() => onChoose(fromScratch + request)}>从零制作</button>}
      {(selected || original) && <button type="button" className="text-button restore-request" disabled={busy}
        onClick={() => onChoose(request)}><Undo2 size={13} />恢复原需求</button>}
      {error && <span className="template-error" role="alert">{error}</span>}
    </div>
    {demo && createPortal(<Suspense fallback={<span role="status">正在打开试用…</span>}>
      <ComponentDemo component={demo.current} choices={demo.choices}
        onSelect={current => setDemo({ ...demo, current })} onClose={() => setDemo(undefined)}/>
    </Suspense>, document.body)}
    {preview && <TemplatePreviewDialog key={preview.id} template={preview} homeRequest={request.trim()} onClose={() => setPreview(undefined)}
      onRemix={() => { setRemix(preview); setPreview(undefined) }} onCreated={onCreated} />}
    {remix && <RemixDialog key={remix.id} template={remix} homeRequest={request.trim()} onClose={() => setRemix(undefined)} onCreated={onCreated} />}
    {example && <Modal portal wide title={example.item.name} className="template-modal" onClose={() => setExample(undefined)}
      footer={<button type="button" className="primary" onClick={() => choose(example.item)}>用这个示例开始</button>}>
      <div className="template-preview"><iframe src={example.url} title={example.item.name + '示例试玩'}
        sandbox="allow-scripts allow-same-origin allow-pointer-lock" referrerPolicy="no-referrer"
        allow="autoplay; fullscreen; gamepad" allowFullScreen /></div>
    </Modal>}
  </>
}
