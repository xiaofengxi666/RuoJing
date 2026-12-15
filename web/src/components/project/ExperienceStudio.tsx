import { useEffect, useState } from 'react'
import { BookOpen, FlaskConical, Library, Save } from 'lucide-react'
import { errMsg } from '../../api'
import type { components } from '../../generated/creator-api'
import { studioApi } from '../../studio-api'
import type { StudioProps } from './StudioDialog'
import { useStudioDraft } from './useStudioDraft'
import './experiments.css'

type Schema = components['schemas']
type Note = Schema['DesignInsight']
type Verdict = Note['verdict']
type Pair = Schema['TrialPair']
const verdicts: Record<Verdict, string> = { unclear: '待验证', helped: '有效', neutral: '未见效果', hurt: '适得其反' }
const prompts = {
  context: ['玩法与场景', '回合制 · 第一次资源分配'],
  problem: ['遇到的问题', '玩家没看到下回合的水位变化'],
  change: ['尝试的修改', '在首次选择前预告下一回合水位'],
  boundary: ['适用边界', '排除依赖隐藏信息的推理玩法'],
  finding: ['实际发现', '玩家开始提前保留资源，仍需复测'],
}
const keys = Object.keys(prompts) as (keyof typeof prompts)[]
const empty = { context: '', problem: '', change: '', boundary: '', finding: '' }
const options = Object.entries(verdicts).map(([key, text]) => <option key={key} value={key}>{text}</option>)

function Comparison({ pair }: { pair: Pair }) {
  return <div className="comparison studio-stack">
    <div className="studio-row"><h4>{pair.route}</h4><small>{pair.device === 'mobile' ? '移动' : '桌面'} · 种子 {pair.seed}</small></div>
    <div className="comparison-frames">{[pair.before, pair.after].map((frame, index) => <div key={frame.revision}>
      <img alt={index ? '实验版结局' : '对照版结局'} src={'data:image/jpeg;base64,' + frame.picture}/>
      <div className="studio-row"><b>{index ? '实验版' : '对照版'} · {frame.phase || '未报告结局'}</b><small>{frame.revision.slice(0, 8)}</small></div>
      <p>断言通过 {frame.passed} / {frame.total}</p>
    </div>)}</div>
    <details><summary>{pair.first_step === null ? '已观测状态一致' : pair.first_step === 0 ? '入口状态已有差异' : '第 ' + pair.first_step + ' 步首次出现状态差异'} · {pair.differences.length} 个结尾字段变化</summary>
      <p>{pair.actions.join(' → ')}</p>
      {pair.differences.map(k => <div key={k} className="studio-row"><b>{k}</b><span>{String(pair.before.fields[k] ?? '—')} → {String(pair.after.fields[k] ?? '—')}</span></div>)}
    </details>
    <small>每版各复跑一次。断言衡量原目标是否保持，时间差、资源和其他改动也可能影响结果。</small>
  </div>
}

function evidence(note: Note) {
  return [note.replay && '版本对照', note.human && '真人反馈'].filter(Boolean).join(' + ') || '仅作者记录'
}

export default function ExperienceStudio({ project, revision, disabled, onBusy, onAskFix, onRecord }: StudioProps) {
  const id = project.id
  const [book, setBook] = useState<Schema['DesignNotebook']>()
  const [draft, setDraft] = useStudioDraft('note', empty)
  const [verdict, setVerdict] = useStudioDraft<Verdict>('verdict', 'unclear')
  const [shared, setShared] = useState(false)
  const [version, setVersion] = useStudioDraft('version', '')
  const [baseline, setBaseline] = useStudioDraft('baseline', '')
  const [feedback, setFeedback] = useStudioDraft('feedback', '')
  const [proof, setProof] = useStudioDraft<Schema['ComparisonProof'] | undefined>('proof', undefined)
  const [stored, setStored] = useState<{ id: string; pair: Pair }>()
  const [requestId, setRequestId] = useStudioDraft('requestId', () => crypto.randomUUID())
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState('all')
  const [kind, setKind] = useState('all')
  const [remove, setRemove] = useState('')
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const route = book?.routes.find(item => item.id === baseline)
  const valid = keys.every(key => draft[key].trim().length >= 2)
  const results = book?.notes.filter(n => (filter === 'all' || filter === n.verdict)
    && (kind === 'all' || (kind === 'trial' && n.replay) || (kind === 'human' && n.human)
      || (kind === 'note' && !n.replay && !n.human) || (kind === 'counter' && n.contrasting_projects))
    && query.toLowerCase().trim().split(/\s+/).every(term => keys.some(key => n[key].toLowerCase().includes(term)))) ?? []

  useEffect(() => {
    const controller = new AbortController()
    void studioApi.experiments(id, controller.signal).then(data => {
      if (controller.signal.aborted) return
      if (data.revision !== revision) throw Error('工程已变化，请刷新概览。')
      setBook(data)
      const hasVersion = data.versions.some(v => v.id === version)
      const hasRoute = data.routes.some(r => r.id === baseline)
      if (!hasVersion) setVersion(data.versions[0]?.id ?? '')
      if (!hasRoute) setBaseline(data.routes[0]?.id ?? '')
      if ((!hasVersion || !hasRoute) && proof) {
        setProof(undefined)
        setMessage('原对照使用的路线或旧版已不可用，请重新对照。')
      }
      if (!data.feedback.some(item => item.id === feedback)) setFeedback('')
    }).catch(reason => { if (!controller.signal.aborted) setError(errMsg(reason)) })
    return () => controller.abort()
  }, [id, revision])

  async function run(label: string, fn: () => Promise<string>) {
    if (disabled || !book) return
    setMessage(label); setError(''); onBusy(true)
    try { setMessage(await fn()) }
    catch (reason) { setError(errMsg(reason)); setMessage('') }
    finally { onBusy(false) }
  }

  function compare() {
    if (!route || !version) return
    setProof(undefined)
    void run('正在隔离副本中重放两版…', async () => {
      setProof(await studioApi.compareVersions(id, { expected_revision: revision, version_id: version,
        baseline_id: route.id, baseline_revision: route.revision }))
      return '保存经验时将附上本次对照。'
    })
  }

  function save() {
    if (!valid) return
    void run('保存中…', async () => {
      setBook(await studioApi.saveExperiment(id, { ...draft, verdict, shared, expected_revision: revision,
        request_id: requestId, feedback_id: feedback || null, ticket: proof?.ticket ?? null }))
      setDraft(empty); setFeedback(''); setShared(false); setVerdict('unclear'); setProof(undefined)
      setQuery(''); setFilter('all'); setKind('all'); setRequestId(crypto.randomUUID())
      return '已保存，可在经验库检查来源。'
    })
  }

  function edit(n: Note, action: Schema['EditExperiment']['action']) {
    void run('更新中…', async () => {
      setBook(await studioApi.editExperiment(id, { expected_revision: revision, id: n.id, updates: n.updates, action }))
      setRemove(''); setStored(undefined)
      return action === 'remove' ? '已删除该记录。' : action === 'private' ? '已停止跨项目共享。' : '已共享结构化经验。'
    })
  }

  function reuse(n: Note) {
    setDraft({ context: n.context, problem: n.problem, change: n.change, boundary: n.boundary, finding: '' })
    setVerdict('unclear'); setProof(undefined); setFeedback(''); setShared(false)
    setMessage('已沿用同一问题和边界，请填写本次发现并重新关联证据。')
  }

  return <div className="studio-grid mechanism-studio experience-studio">
    <section>
      <div className="studio-row"><h3><FlaskConical size={17}/> 记录一次尝试</h3><small>每项 2 至 320 字</small></div>
      <fieldset disabled={disabled || !book}>
        {keys.map(key => <label key={key}>{prompts[key][0]}<input data-note={key} maxLength={320} value={draft[key]}
          placeholder={prompts[key][1]} onChange={e => setDraft({ ...draft, [key]: e.target.value })}/></label>)}
        <div className="studio-fields">
          <label>作者判断<select data-verdict value={verdict} onChange={e => setVerdict(e.target.value as Verdict)}>{options}</select></label>
          <label>本版真人反馈<select value={feedback} onChange={e => setFeedback(e.target.value)}>
            <option value="">不关联</option>{book?.feedback.map(f => <option key={f.id} value={f.id}>{f.observation}</option>)}
          </select></label>
        </div>
        {project.engine === 'web' && <div className="experiment-setup studio-stack">
          <h4>对照复跑 <small>· 可选</small></h4>
          <div className="studio-fields">
            <label>旧版本<select value={version} onChange={e => { setVersion(e.target.value); setProof(undefined) }}>
              {!book?.versions.length && <option>暂无其他版本</option>}
              {book?.versions.map(v => <option key={v.id} value={v.id}>{v.label} · {v.revision.slice(0, 8)}</option>)}
            </select></label>
            <label>体验锁路线<select value={baseline} onChange={e => { setBaseline(e.target.value); setProof(undefined) }}>
              {!book?.routes.length && <option>暂无合适路线</option>}
              {book?.routes.map(r => <option key={r.id} value={r.id}>{r.name}</option>)}
            </select></label>
          </div>
          {!route && <button className="text-button" onClick={onRecord}>去录制带断言的操作路线</button>}
          {!version && <small>修改并保存过一版工程后即可对照。</small>}
          <div className="studio-row">
            <button className="secondary experiment-compare" disabled={!route || !version} onClick={compare}>{proof ? '重新复跑' : '用同一输入复跑'}</button>
            {proof && <button className="text-button" onClick={() => { setProof(undefined); setMessage('') }}>取消附加</button>}
          </div>
        </div>}
        <label className="studio-check"><input type="checkbox" checked={shared} onChange={e => setShared(e.target.checked)}/>本机其他项目也可检索这些经验</label>
        <small>智能体可读取本项目和已共享的经验文字与证据概况。截图、操作和反馈原文留在来源项目。</small>
        <button className="primary experiment-save" onClick={save} disabled={!valid}><Save size={14}/> 保存经验</button>
      </fieldset>
      {error && <p role="alert">{error}</p>}
      {message && <p role="status">{message}</p>}
    </section>
    <section>
      {proof && <Comparison pair={proof.pair}/>}
      <div className="studio-row"><h3><Library size={17}/> 经验库</h3><small>找到 {results.length} 条</small></div>
      <div className="studio-fields experiment-search">
        <label>查找经验<input type="search" placeholder="玩法、问题、边界…" value={query} onChange={e => setQuery(e.target.value)}/></label>
        <label>判断<select value={filter} onChange={e => setFilter(e.target.value)}><option value="all">全部</option>{options}</select></label>
        <label>证据<select value={kind} onChange={e => setKind(e.target.value)}>
          <option value="all">全部</option><option value="trial">有对照</option><option value="human">有真人反馈</option>
          <option value="note">仅笔记</option><option value="counter">有不同结论</option>
        </select></label>
      </div>
      {book?.warnings.map(w => <p role="alert" key={w}>{w}</p>)}
      {book && !results.length && <div className="mechanic-empty">
        <BookOpen size={34}/><h3>{book.notes.length ? '没有相符的经验' : '先记下一次设计决定'}</h3>
        <p>{book.notes.length ? '换个关键词或放宽证据筛选。' : '包括无效和反作用的尝试。新项目沿用同一条件复验后，可以看到哪些判断一致，哪些还存在分歧。'}</p>
      </div>}
      {results.length > 0 && <small>按玩法、问题、修改、边界相同的记录统计有证据的项目。同工程或相同版本只计一次。作者判断需结合原始证据理解。</small>}
      {results.map(n => <article key={n.id} className="experiment-note studio-stack" data-verdict={n.verdict}>
        <div className="studio-row"><b>{verdicts[n.verdict]} · {n.context}</b>
          <small>{n.local ? n.revision + (n.shared ? ' · 已共享' : ' · 本项目') : '本机共享'} · {new Date(n.created_at).toLocaleDateString()}</small></div>
        <h4>{n.problem}</h4><p>尝试了{n.change}。{n.finding}</p><p>适用边界　{n.boundary}</p>
        <small>{evidence(n)} {n.replay && ' · ' + n.replay}</small>
        {n.missing && <p role="alert">部分证据无法核对，已排除。</p>}
        <p>{n.verdict === 'unclear' ? '等待明确判断' : '同结论 ' + n.supporting_projects + ' 个项目 · 不同结论 ' + n.contrasting_projects + ' 个项目'}
          {n.supporting_projects < 2 && ' · 样本不足'}</p>
        {stored?.id === n.id && <Comparison pair={stored.pair}/>}
        <div className="studio-actions">
          {n.local && n.replay && <button className="text-button view-proof" disabled={disabled} onClick={() => {
            if (stored?.id === n.id) setStored(undefined)
            else void run('读取对照…', async () => { setStored({ id: n.id, pair: await studioApi.experimentProof(id, n.id) }); return '' })
          }}>{stored?.id === n.id ? '收起对照' : '查看对照'}</button>}
          <button className="text-button" disabled={disabled} onClick={() => reuse(n)}>同条件复验</button>
          <button className="text-button" disabled={disabled} onClick={() => onAskFix(
            '请评估以下设计经验在本项目的适用性，保留原路线并设计验证，先核对反例。\n' +
            [n.context, n.problem, n.change, n.boundary, verdicts[n.verdict], n.finding, evidence(n)].join(' · '))}>带入制作草稿</button>
          {n.local && <>
            <button className="text-button share-note" disabled={disabled} onClick={() => edit(n, n.shared ? 'private' : 'share')}>{n.shared ? '停止共享' : '跨项目共享'}</button>
            <button className="text-button" disabled={disabled} onClick={() => setRemove(remove === n.id ? '' : n.id)}>{remove === n.id ? '取消' : '删除'}</button>
            {remove === n.id && <button className="secondary" disabled={disabled} onClick={() => edit(n, 'remove')}>确认删除记录与对照</button>}
          </>}
        </div>
      </article>)}
    </section>
  </div>
}
