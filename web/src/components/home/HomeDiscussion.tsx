import { useLayoutEffect, useMemo, useRef, useState, type RefObject } from 'react'
import { createPortal } from 'react-dom'
import { ArrowUp, BookPlus, Bot, BrainCircuit, FileText, Lightbulb, LoaderCircle, Map, MessageSquarePlus, Paperclip, Scale, Sparkles, Square, StickyNote, User, Users } from 'lucide-react'
import { discussionContext, earlierQuestions, type DiscussionPerspective } from '../../creation-discussion'
import type { Project } from '../../types'
import Markdown from '../shared/Markdown'
import Modal from '../shared/Modal'
import type { useAttachments } from '../team/ComposerAttachments'
import type { PlusEntry } from '../team/ComposerPlusMenu'
import type { useVoiceInput } from '../team/useVoiceInput'
import type { useHomeDiscussion } from './useHomeDiscussion'
import CreationSelect from './CreationSelect'
import DiscussionMindDialog from './DiscussionMindDialog'
import DiscussionSaveDialog from './DiscussionSaveDialog'

const suggestions = [
  { label: '玩法脑暴', icon: Lightbulb, prompt: '我想做一个宠物养成和模拟经营结合的游戏，有什么创新玩法？' },
  { label: '平衡分析', icon: Scale, prompt: '经营游戏前期总是缺钱，后期钱又花不完。怎么判断该调整哪一处数值？' },
  { label: '立项讨论', icon: Map, prompt: '我想独立做一款治愈系探索游戏。先问我几个问题，帮我定出第一周能验证的核心玩法。' },
]

type Props = {
  discussion: ReturnType<typeof useHomeDiscussion>
  inputRef: RefObject<HTMLTextAreaElement | null>
  attachments: ReturnType<typeof useAttachments>
  voice: ReturnType<typeof useVoiceInput>
  projects: Project[]
  busy: boolean
  setupLabel: string
  configureModel: () => void
  expertMenu: Extract<PlusEntry, { kind: 'submenu' }>
  perspective: DiscussionPerspective
  unavailable: boolean
  productionPrompt: string
  onHandoff: (draft: string) => void
}

function PerspectiveSelect({ menu, disabled }: { menu: Props['expertMenu']; disabled: boolean }) {
  const choices = menu.groups.flatMap(group => group.options)
  const options = choices.map(({ id, label, description, icon, badge, disabled }) => {
    if (id === 'agent') return { value: id, icon: Bot, label, description: '直接讨论创意、玩法和可行性' }
    if (id === 'auto') return { value: id, icon, label, description: '根据问题选择合适的专业视角' }
    if (id === 'team:') return { value: id, icon: Users, label: '专家团', description: '综合不同专业的意见，比较方案和取舍' }
    return { value: id, label, description, icon, disabled, badge: id.startsWith('expert:') ? '单个专家' : badge }
  })
  const value = choices.find(item => item.checked)?.id ?? ''
  return <CreationSelect label="对话视角" hint="由一个模型回答。所选角色也会用于制作。" disabled={disabled} value={value}
    icon={value === 'agent' ? Bot : value.startsWith('expert:') ? User : value === 'auto' ? Sparkles : Users}
    options={options} placeholder={menu.value} onChange={id => choices.find(item => item.id === id)?.onSelect()}/>
}

export default function HomeDiscussion({ discussion, inputRef, attachments, voice, projects, busy, setupLabel, configureModel,
  perspective, expertMenu, unavailable, productionPrompt, onHandoff }: Props) {
  const { turns, draft, setDraft, pending, error, ask, stop, reset } = discussion
  const [dialog, setDialog] = useState<'canvas' | 'knowledge' | 'reset' | 'mind' | null>(null)
  const [proposal, setProposal] = useState('')
  const log = useRef<HTMLDivElement>(null)
  const latest = turns.at(-1)
  const locked = busy || !!pending || voice.active
  const upload = attachments.entries.find(entry => entry.id === 'upload')
  const contextLabel = useMemo(() => {
    const recent = discussionContext(turns)
    if (recent.length === turns.length) return '仅在当前创作页保留'
    const earlier = earlierQuestions(turns, recent).length
    return `对话参考最近 ${recent.length} 轮` + (earlier ? `，整理方案时另含 ${earlier} 条早期发言` : '')
      + (earlier + recent.length < turns.length ? '，更早内容已超出范围' : '')
  }, [turns])
  const alreadyIncluded = productionPrompt.includes(proposal)
  const combined = alreadyIncluded ? productionPrompt : `${proposal}\n\n原制作草稿：\n${productionPrompt}`

  useLayoutEffect(() => {
    const current = log.current
    const last = current?.lastElementChild
    if (!current || !(last instanceof HTMLElement)) return
    const showLatest = () => {
      const questionHeight = last.firstElementChild?.clientHeight ?? 0
      // A long GameMind excerpt can occupy several screens. Keep the start of the answer visible.
      current.scrollTop = last.offsetTop + Math.max(0, questionHeight - current.clientHeight / 3)
    }
    showLatest()
    const observer = new ResizeObserver(showLatest)
    observer.observe(current)
    return () => observer.disconnect()
  }, [turns])

  const submit = async (action: 'chat' | 'design' | 'handoff') => {
    if (locked || unavailable) return
    if (setupLabel) return configureModel()
    const result = await ask(action, perspective)
    if (result) {
      if (productionPrompt.trim() && result !== productionPrompt) setProposal(result)
      else onHandoff(result)
    } else if (action === 'chat') inputRef.current?.focus()
  }

  return <>
    {latest && <section className="discussion-thread" aria-label="创意对话">
      <div className="discussion-header">
        <span>{contextLabel}</span>
        <button type="button" disabled={locked} onClick={() => setDialog('reset')}><MessageSquarePlus size={15}/>新对话</button>
      </div>
      <div className="discussion-log" role="log" aria-label="对话记录" tabIndex={0} ref={log}>
        {turns.map((turn, index) => <article key={index}>
          <div className="discussion-question">{turn.question}</div>
          <div className="discussion-answer"><Sparkles size={17} aria-label="若境"/><Markdown content={turn.answer}/></div>
        </article>)}
      </div>
      <div className="discussion-actions">
        <button type="button" disabled={locked || unavailable} onClick={() => void submit('design')}><FileText size={15}/>生成策划案</button>
        <button type="button" disabled={locked || !projects.length} onClick={() => setDialog('canvas')}><StickyNote size={15}/>导入画布</button>
        <button type="button" disabled={locked || !projects.length} onClick={() => setDialog('knowledge')}><BookPlus size={15}/>加入项目知识</button>
        <button type="button" disabled={locked || unavailable} className="discussion-handoff" title="仅将已发送的对话整理成制作草稿" onClick={() => void submit('handoff')}><Sparkles size={15}/>转为制作</button>
      </div>
      {!projects.length && <small>有项目后，可将回复保存为画布便签或项目知识草稿。</small>}
    </section>}
    <form className="composer hero-composer discussion-composer" {...attachments.dropProps}
      onSubmit={event => { event.preventDefault(); void submit('chat') }}>
      {attachments.input}
      {attachments.chips}
      <textarea ref={inputRef} id="home-idea" aria-label="对话内容" aria-describedby="discussion-hint" maxLength={8000}
        rows={3} value={draft} disabled={busy} readOnly={!!pending} onChange={event => setDraft(event.target.value)} onPaste={attachments.onPaste}
        placeholder={latest ? '继续聊聊你的想法…' : '描述你的游戏创意，或者问我任何问题…'}
        onKeyDown={event => {
          if (event.nativeEvent.isComposing || event.key !== 'Enter' || !(event.ctrlKey || event.metaKey)) return
          event.preventDefault()
          if (!event.repeat) void submit('chat')
        }}/>
      {!attachments.items.length && !latest && !draft.trim() && <div className="home-prompt-ideas" role="group" aria-label="对话灵感">
        {suggestions.map(choice => <button type="button" key={choice.label} disabled={locked}
          onClick={() => { setDraft(choice.prompt); inputRef.current?.focus() }}><choice.icon size={14}/>{choice.label}</button>)}
      </div>}
      {voice.feedback}
      {error && <div className="discussion-error" role="alert">{error}</div>}
      {unavailable && <div className="discussion-error" role="status">所选专家暂不可用，请稍候或切换对话视角。</div>}
      <div className="composer-bar discussion-bar">
        <div className="discussion-tools">
          {upload?.kind === 'action' && <button type="button" className="icon-btn" aria-label="为制作暂存附件" title="为制作暂存附件，不发送给对话模型" onClick={upload.onClick} disabled={upload.disabled || !!pending}><Paperclip size={18}/></button>}
          <PerspectiveSelect menu={expertMenu} disabled={locked}/>
          {!!projects.length && <button type="button" className="discussion-mind" aria-label="引用 GameMind 项目概览"
            title="引用 GameMind 项目概览" disabled={locked} onClick={() => setDialog('mind')}><BrainCircuit size={16}/><span>GameMind</span></button>}
        </div>
        <span id="discussion-hint" role="status">{pending ? <><LoaderCircle size={15} className="spin"/>{pending === 'chat' ? '正在回复…' : pending === 'design' ? '正在生成策划案…' : '正在整理制作需求…'}</>
          : attachments.items.length ? '附件仅用于制作，不会随对话上传' : '只发送文字，不创建项目或执行任务'}</span>
        <div className="discussion-controls">
          {voice.button}
          {pending ? <button key="stop" type="button" className="discussion-send" onClick={event => { event.preventDefault(); stop() }}><Square size={14}/>停止</button>
            : <button key="send" type="submit" className="discussion-send" disabled={locked || unavailable || (!setupLabel && !draft.trim())} title={setupLabel || 'Ctrl + Enter 发送'}>
              {setupLabel || '发送'}<ArrowUp size={16}/></button>}
        </div>
      </div>
    </form>
    {dialog === 'mind' && createPortal(<DiscussionMindDialog projects={projects} draft={draft} onClose={() => setDialog(null)}
      onInsert={value => {
        setDraft(value)
        setDialog(null)
        requestAnimationFrame(() => {
          inputRef.current?.focus()
          inputRef.current?.setSelectionRange(value.length, value.length)
        })
      }}/>, document.body)}
    {latest && (dialog === 'canvas' || dialog === 'knowledge') && createPortal(
      <DiscussionSaveDialog target={dialog} projects={projects} turns={turns} onClose={() => setDialog(null)}/>, document.body)}
    {dialog === 'reset' && createPortal(<Modal title="开始新对话？" onClose={() => setDialog(null)} footer={<>
      <button className="btn" onClick={() => setDialog(null)}>取消</button>
      <button className="primary" onClick={() => { reset(); setDialog(null) }}>开始新对话</button>
    </>}>当前对话记录将清空。未发送的文字、制作草稿和附件会保留。</Modal>, document.body)}
    {proposal && createPortal(<Modal title="制作框里已有草稿" className="discussion-dialog" onClose={() => setProposal('')} footer={<>
      <button className="btn" onClick={() => setProposal('')}>返回对话</button>
      <button className="btn" onClick={() => onHandoff(proposal)}>替换原稿</button>
      <button className="primary" disabled={combined.length > 8000} onClick={() => onHandoff(combined)}>{alreadyIncluded ? '继续编辑原稿' : '合并到制作框'}</button>
    </>}>
      <p>{alreadyIncluded ? '原稿已包含这份需求。继续编辑会保留你补充的内容。' : '选择如何放入新需求，之后仍可编辑。现在不会开始制作。'}</p>
      <details><summary>查看原稿</summary><pre>{productionPrompt}</pre></details>
      <pre>{proposal}</pre>
      {combined.length > 8000 && <small>合并后超过 8000 字，请先精简原稿或选择替换。</small>}
    </Modal>, document.body)}
  </>
}
