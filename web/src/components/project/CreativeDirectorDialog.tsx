import { useEffect, useRef, useState } from 'react'
import { ArrowLeft, ArrowUpRight, Clapperboard, GitFork, History, LoaderCircle, PackageOpen, RefreshCw, Rewind, Route } from 'lucide-react'
import { api, errMsg } from '../../api'
import { creativeChoice, creativeDraft } from '../../creative-director'
import type { CreativeDeck, CreativeIdea, Project } from '../../types'
import { worldSources } from '../../world-model'
import Modal from '../shared/Modal'
import { ResourceLink } from '../shared/Resource'
import './creative-director.css'

type Props = {
  pid: string; revision: string; disabled: boolean; onClose: () => void; onBack: () => void; onRecord?: () => void
  onAskFix?: (text: string) => void; onPrototype: (child: Project) => void
}

const icons = { rewind: Rewind, switch: Route, cargo: PackageOpen }
const signals = { lost: '失败节点', loop: '重复状态', idle: '未见变化', gain: '收益增加' }

export default function CreativeDirectorDialog({ pid, revision, disabled, onClose, onBack, onRecord, onAskFix, onPrototype }: Props) {
  const [refresh, setRefresh] = useState(0)
  const [deck, setDeck] = useState<CreativeDeck | null>(null)
  const [selected, setSelected] = useState<CreativeIdea['id']>()
  const [preview, setPreview] = useState('')
  const [error, setError] = useState('')
  const [confirming, setConfirming] = useState(false)
  const [saving, setSaving] = useState(false)
  const retry = useRef('')
  const idea = deck?.ideas.find(item => item.id === selected) ?? deck?.ideas[0]
  const cue = idea?.cue
  const stale = disabled || (!!deck && deck.revision !== revision)
  const blocked = stale || saving

  useEffect(() => {
    const request = new AbortController()
    setDeck(null); setPreview(''); setError(''); setConfirming(false)
    void api.creativeDirector(pid, request.signal).then(result => {
      if (!request.signal.aborted) setDeck(result)
    }).catch(reason => { if (!request.signal.aborted) setError(errMsg(reason)) })
    return () => request.abort()
  }, [pid, revision, refresh])

  useEffect(() => {
    if (!deck || !idea || stale) return
    const request = new AbortController()
    retry.current = crypto.randomUUID()
    setPreview(''); setError(''); setConfirming(false)
    void api.previewIdea(pid, creativeChoice(deck, idea), request.signal).then(result => {
      if (!request.signal.aborted) setPreview(result.url)
    }).catch(reason => { if (!request.signal.aborted) setError(errMsg(reason)) })
    return () => request.abort()
  }, [pid, deck, idea, stale])

  async function keep() {
    if (!deck || !idea || blocked || !preview || !confirming) return
    setSaving(true); setError('')
    try {
      const child = await api.keepIdea(pid, { ...creativeChoice(deck, idea), request_id: retry.current })
      onPrototype(child)
    } catch (reason) {
      setError(errMsg(reason)); setSaving(false); setConfirming(false)
    }
  }

  return <Modal wide className="creative-director" title={<><Clapperboard size={19}/> 创意导演</>}
    onClose={() => { if (!saving) onClose() }}
    headerActions={<button type="button" className="text-button" onClick={() => setRefresh(value => value + 1)}
      disabled={saving || (!deck && !error)}><RefreshCw size={14}/> 刷新创意</button>}
    footer={confirming && idea ? <>
      <span className="director-confirm">将「{idea.title}」另存为 Web 2D 项目并打开。保留玩法验证单，不复制原作和基线。</span>
      <button type="button" className="secondary" disabled={saving} onClick={() => setConfirming(false)}>取消</button>
      <button type="button" className="primary director-create" disabled={blocked} onClick={() => void keep()}>
        {saving && <LoaderCircle size={15} className="spin"/>}创建并打开</button>
    </> : <>
      <button type="button" className="secondary director-back" onClick={onBack}><ArrowLeft size={14}/> 世界模型</button>
      {onAskFix && <button type="button" className="secondary director-draft" disabled={blocked || !idea}
        onClick={() => { if (deck && idea) onAskFix(creativeDraft(deck, idea)) }}>生成评估草稿</button>}
      <button type="button" className="primary director-keep" disabled={blocked || !preview} onClick={() => setConfirming(true)}>
        <GitFork size={15}/> 保留为新项目</button>
    </>}>
    {stale && <p role="alert">工程已更新或正在制作，请重新加载稳定版本后再试。</p>}
    {error && <p role="alert">{error}</p>}
    {!deck && !error && <p role="status">正在核对设计版本和可用线索…</p>}
    {deck && idea && <>
      <p className="director-intro">不用先做出游戏。用独立原型验证玩法假设，有本版试玩记录时再参考实际表现。由本地规则生成，不修改原作，不计入验收。</p>
      {deck.warnings.map(warning => <p role="status" key={warning}>{warning}</p>)}
      <nav className="director-cards" aria-label="创意方向">
        {deck.ideas.map(item => {
          const Icon = icons[item.id]
          return <button type="button" key={item.id} data-idea={item.id} aria-pressed={idea.id === item.id} disabled={saving}
            onClick={() => { if (item !== idea) { setPreview(''); setConfirming(false); setSelected(item.id) } }}>
            <Icon size={18}/><strong>{item.title}</strong><small>{item.cue ? signals[item.cue.kind] : '设计假设'}</small>
            <span>{item.brief.features.join(' × ')}</span>
          </button>
        })}
      </nav>
      <section className="director-stage" aria-label={idea.title}>
        <article>
          <h3>{idea.brief.question}</h3>
          <div className="director-clue">
            {cue ? <><strong>{worldSources[cue.route.source]} · {cue.route.name}</strong><p>{cue.detail}</p>
              <ResourceLink href={cue.route.report_url} target="_blank">查看试玩原件 <ArrowUpRight size={13}/></ResourceLink>
              <small>操作后的变化并不证明因果。</small></> : <>
              <strong>设计假设 · 尚无直接线索</strong>
              <p>试试这个独立原型，观察玩家在哪一步犹豫，判断是否值得引入项目。</p>
              {onRecord && <button type="button" className="text-button" onClick={onRecord} disabled={blocked}><History size={14}/> 去时光机</button>}
            </>}
          </div>
          <p>{idea.controls}</p><small>{idea.transfer}</small>
        </article>
        <div className="director-play">
          {preview ? <iframe title={`${idea.title}原型试玩`} src={preview} sandbox="allow-scripts allow-same-origin" referrerPolicy="no-referrer"/>
            : <span role="status">{error || stale ? '原型不可用，请刷新后重试。' : '正在生成独立航线…'}</span>}
        </div>
        <dl className="director-criteria">
          <dt>保留</dt><dd>{idea.brief.keep_if}</dd>
          <dt>调整</dt><dd>{idea.brief.change_if}</dd>
        </dl>
      </section>
    </>}
  </Modal>
}
