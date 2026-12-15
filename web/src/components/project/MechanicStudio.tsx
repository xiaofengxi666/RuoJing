import { useEffect, useRef, useState } from 'react'
import { CheckCircle2, ChevronDown, Dna, Dice5, FolderPlus, ListChecks, Sparkles } from 'lucide-react'
import { api, errMsg, saveDownload } from '../../api'
import { exportRecipe, matchingIdea, maxRecipeBytes, readRecipe, type Recipe } from '../../mechanic-recipe'
import type { components } from '../../generated/creator-api'
import { lessonLines, mixedExample, toggleLessonGene } from '../../lesson-plan'
import LessonReplay, { type Demonstration } from './LessonReplay'
import type { StudioProps } from './StudioDialog'
import { useStudioDraft } from './useStudioDraft'

type Family = components['schemas']['Lesson']['family']
type Gene = components['schemas']['Gene']
type Trial = { recipe: Recipe; result: components['schemas']['MechanicResult']; requests: string[] }
const families = { ice: '冰面滑行', trail: '步行迷宫', lights: '翻灯阵列', pulse: '单键换轨' }
const moves: Record<string, string> = { U: '↑', D: '↓', L: '←', R: '→', W: '等待', S: '换轨', H: '保持', Z: '回溯' }
const explain = (route: string) => [...route].map(a => moves[a] || a).join(' · ')
const examples = {
  ice: '第一关学会滑行\n第二关学会等待\n第三关找到两种不同的通关方式',
  trail: '基础步行\n收集印记\n等待并收集印记\n两条路线',
  lights: '学会翻灯\n学会等待\n两条路线',
  pulse: '学会换轨\n练习节拍\n两种策略',
}
const pitch = '只有一个按钮，每局一分钟，失败时只差一步。'
const defaults: Record<Family, string[]> = { ice: ['rewind', 'delay'], trail: ['rune', 'bonus'], lights: ['diagonal', 'rewind'], pulse: ['chain', 'shield'] }

function Analysis({ lesson, number, catalog, watch }: { watch: (demo: Demonstration) => void; lesson: components['schemas']['Lesson']; number: number; catalog: Gene[] }) {
  const pulse = lesson.family === 'pulse'
  return <details className="lesson-proof">
    <summary><CheckCircle2 size={14}/> 第 {number} 关 · {families[lesson.family]} · {lesson.objective}<ChevronDown size={15}/></summary>
    <p>{lesson.genes.map(id => catalog.find(g => g.id === id)?.name).join(' / ') || '基本规则'} · 搜索 {lesson.tried} 张地图，展开 {lesson.states} 个状态。首条路线有 {lesson.decisions} 处可选不同操作。</p>
    {lesson.mandatory_wait && <p>禁用等待后，在本关步数上限内没有解。</p>}
    {!!lesson.prior && <p>照搬此前同玩法的 {lesson.prior} 条已知解法均未通关。</p>}
    {lesson.routes.map((item, i) => <div key={item.route}>
      <strong>{lesson.routes.length === 1 ? '可行解' : i ? '高奖励' : '省操作'} · {item.cost} {pulse ? '次换轨' : '步'} · {item.score} 分</strong>
      <div className="studio-row"><p data-solution={item.route}>{explain(item.route)}</p>
        <button className="text-button watch-solution" onClick={() => watch({ lesson, number, route: item.route, win: item, label: '解法演示' })}>演示解法</button>
      </div>
    </div>)}
    {lesson.miss && <div className="studio-row">
      <p>改一步后未通关 · {explain(lesson.miss)}</p>
      <button className="text-button watch-miss" onClick={() => watch({ lesson, number, route: lesson.miss, negative: true, label: '反例' })}>演示反例</button>
    </div>}
    {!!lesson.genes.length && <details className="gene-probes"><summary>验证了 {lesson.genes.length} 项机制 · 看触发过程</summary>
      {Object.entries(lesson.witnesses).map(([key, route]) => {
        const gene = catalog.find(g => g.id === key)!
        return <div className="studio-row" key={key}>
          <div><b>{gene.name}</b><p>{explain(route)}</p></div>
          <button className="text-button" onClick={() => watch({ lesson, number, route, label: gene.name })}>演示触发</button>
        </div>
      })}
    </details>}
    {!!Object.keys(lesson.rejected).length && <small>淘汰 · {Object.entries(lesson.rejected).map(([k, v]) => k + ' ' + v).join('，')}</small>}
  </details>
}

function MechanicStudio({ project, revision, goal, disabled, onBusy, onAskFix, onPrototype, teach }: StudioProps & { teach?: boolean }) {
  const [catalog, setCatalog] = useState<Gene[]>([])
  const [mode, setMode] = useStudioDraft<Recipe['mode']>('mode', teach ? 'teach' : 'invent')
  const [family, setFamily] = useStudioDraft<Family>('family', 'ice')
  const [genes, setGenes] = useStudioDraft('genes', defaults.ice)
  const [intent, setIntent] = useStudioDraft('intent', teach ? examples.ice : goal.trim().slice(0, 600) || pitch)
  const [lessonIndex, setLessonIndex] = useStudioDraft('lessonIndex', 0)
  const lessonRows = teach ? lessonLines(intent, family) : []
  const selectedIndex = Math.min(lessonIndex, Math.max(0, lessonRows.length - 1))
  const activeLesson = lessonRows[selectedIndex]
  const [seed, setSeed] = useStudioDraft('seed', 123)
  const [limit, setLimit] = useStudioDraft('limit', 10)
  const [period, setPeriod] = useStudioDraft('period', 2)
  const [delay, setDelay] = useStudioDraft('delay', 2)
  const [seconds, setSeconds] = useStudioDraft('seconds', 30)
  const [pending, setPending] = useState('')
  const [trial, setTrial] = useState<Trial>()
  const [choice, setChoice] = useState(0)
  const [imported, setImported] = useStudioDraft<string | undefined>('expectedGameplay', undefined)
  const input = useRef<HTMLInputElement>(null)
  const [demo, setDemo] = useState<Demonstration>()
  function watch(next: Demonstration) {
    setDemo({ ...next })
    requestAnimationFrame(() => document.querySelector('.mechanism-studio section:last-child')?.scrollIntoView({ block: 'nearest' }))
  }
  const [error, setError] = useState('')
  const compose = mode === 'compose'
  const recipe: Recipe = { mode, family, expected_revision: revision, genes: compose ? genes : [], intent: compose ? '' : intent, seed, limit, period, delay, seconds }
  const idea = trial?.result.ideas[choice]
  const match = matchingIdea(trial?.result.ideas ?? [], imported)
  const changed = JSON.stringify(trial?.recipe) !== JSON.stringify(recipe)
  const valid = (compose || !!intent.trim()) && [seed, limit, period, delay, seconds].every(Number.isInteger)
    && seed >= 0 && seed <= 4294967295 && limit >= 4 && limit <= 14 && period >= 2 && period <= 4 && delay >= 1 && delay <= 4 && seconds >= 5 && seconds <= 120

  useEffect(() => {
    const controller = new AbortController()
    void api.genes(project.id, controller.signal).then(setCatalog).catch(reason => {
      if (!controller.signal.aborted) setError(errMsg(reason))
    })
    return () => controller.abort()
  }, [project.id])

  async function loadRecipe(file: File) {
    if (disabled) return
    onBusy(true); setError('')
    try {
      if (file.size > maxRecipeBytes) throw Error('玩法配方不能超过 16 KiB。')
      const data = readRecipe(await file.text(), !!teach, catalog)
      const values = data.recipe
      setMode(values.mode); setFamily(values.family); setSeed(values.seed)
      setGenes(values.mode === 'compose' ? values.genes : defaults[values.family])
      setIntent(values.mode === 'compose' ? pitch : values.intent)
      setLimit(values.limit); setPeriod(values.period); setDelay(values.delay); setSeconds(values.seconds)
      setLessonIndex(0); setChoice(0); setTrial(undefined); setDemo(undefined)
      setImported(data.gameplay_revision)
    } catch (reason) { setError(errMsg(reason)) }
    finally { onBusy(false) }
  }

  function download() {
    if (!idea || !trial || changed) return
    const json = exportRecipe(trial.recipe, idea.gameplay_revision)
    const name = (teach ? '教学关' : '玩法') + '-配方-' + recipe.seed + '-' + idea.gameplay_revision.slice(0, 8)
    saveDownload(new Blob([json], { type: 'application/json' }), name + '.json')
  }

  async function run(keep = false) {
    if (disabled || !valid) return
    setPending(keep ? '正在创建独立项目…' : '正在搜索地图、复跑解法…'); setError(''); onBusy(true)
    try {
      if (keep && idea && trial && !changed) {
        const child = await api.keepMechanic(project.id, { recipe: trial.recipe, fingerprint: idea.fingerprint, request_id: trial.requests[choice] })
        onPrototype(child)
      } else if (!keep) {
        setTrial(undefined); setDemo(undefined)
        const result = await api.solveMechanics(project.id, recipe)
        setChoice(Math.max(0, matchingIdea(result.ideas, imported)))
        setTrial({ recipe, result, requests: result.ideas.map(() => crypto.randomUUID()) })
      }
    } catch (reason) { setError(errMsg(reason)) }
    finally { setPending(''); onBusy(false) }
  }

  function changeFamily(next: Family) {
    if (teach && Object.values(examples).includes(intent)) setIntent(examples[next])
    setFamily(next); setGenes(defaults[next])
  }

  return <div className="studio-grid mechanism-studio">
    <section>
      <div className="studio-row"><h3>{teach ? '教学路线' : '从体验发明玩法'}</h3>
        {!teach && <div className="studio-switch">{(['invent', 'compose'] as const).map(k => <button key={k} aria-pressed={mode === k} disabled={disabled}
          data-mode={k} onClick={() => setMode(k)}>{k === 'invent' ? '体验描述' : '自由组合'}</button>)}</div>}
      </div>
      <details className="recipe-transfer">
        <summary>导入或导出玩法配方</summary>
        <small>配方包含目标文字、机制、参数与种子。请先检查文字再分享。导入会替换这里的设置，请重新求解以核对玩法。</small>
        <input type="file" accept=".json,application/json" hidden ref={input} aria-label="选择玩法配方" onChange={e => {
          const file = e.target.files?.[0]
          e.target.value = ''
          if (file) void loadRecipe(file)
        }}/>
        <div className="studio-actions">
          <button className="secondary small import-recipe" disabled={disabled || !catalog.length} onClick={() => input.current?.click()}>导入 JSON</button>
          <button className="secondary small export-recipe" disabled={disabled || !idea || changed} onClick={download}>导出当前配方</button>
        </div>
      </details>
      {imported && <div className="recipe-match" role="status">
        {!trial || changed ? '已载入参考配方，请重新求解。' : match < 0
          ? '这次没有复现原配方，请核对设置及规则版本。'
          : (trial.result.ideas.length > 1 ? '方案 ' + (match + 1) + ' ' : '') + '已复现原配方的规则、关卡和参数。'}
        <button className="text-button" disabled={disabled} onClick={() => setImported(undefined)}>结束核对</button>
      </div>}
      <fieldset disabled={disabled}>
        {!compose && <label>{teach ? '每行一关，支持 2 至 6 关' : '希望玩家经历什么'}
          <textarea rows={teach ? 5 : 3} value={intent} maxLength={600} onChange={e => setIntent(e.target.value)}/></label>}
        {teach ? <>
          <small>可写基础操作、等待、收集印记、两种路线，也能在一关同时要求等待、取印与双解。滑行、步行、翻灯、换轨会切换后续玩法。</small>
          <div className="studio-row">
            <button type="button" className="text-button mixed-course" onClick={() => { setIntent(mixedExample); setLessonIndex(1) }}>填入跨玩法六关示例</button>
            <button type="button" className="text-button" onClick={() => { setIntent(examples[family]); setLessonIndex(0) }}>恢复起始玩法示例</button>
          </div>
          {activeLesson && lessonRows.length <= 6 && <details className="lesson-genes">
            <summary>逐关附加机制 · 已选 {lessonRows.reduce((sum, row) => sum + row.extras.length, 0)} 项</summary>
            <label>选择关卡<select value={selectedIndex} onChange={e => setLessonIndex(+e.target.value)}>
              {lessonRows.map((row, i) => <option key={i} value={i}>第 {i + 1} 关 · {families[row.family]} · {row.goal}</option>)}
            </select></label>
            <div className="studio-row">{catalog.filter(g => g.families.includes(activeLesson.family)).map(g => {
              const selected = activeLesson.extras.includes(g.name)
              const next = toggleLessonGene(lessonRows, selectedIndex, g.name)
              return <button type="button" className="lesson-gene" data-extra={g.id} key={g.id} title={g.description}
                disabled={next.length > 600} aria-pressed={selected} onClick={() => setIntent(next)}>{g.name}</button>
            })}</div>
            <small>加号后的机制仅用于所选关。目标自带的机制和必要依赖会保留，求解后可逐项查看触发过程。</small>
          </details>}
        </>
          : !compose && <small>本地按单键、滑行、翻灯、等待、收集、容错等线索组合候选。时长用于换轨玩法。</small>}
        <div className="studio-fields">
          <label>{teach ? '起始玩法' : compose ? '基础机制' : '偏好玩法'}<select className="family" value={family} onChange={e => changeFamily(e.target.value as Family)}>
            {Object.entries(families).map(([key, name]) => <option value={key} key={key}>{name}</option>)}
          </select></label>
          <label>随机种子<input type="number" value={seed} min={0} max={4294967295} onChange={e => setSeed(+e.target.value)}/></label>
          <button className="secondary small" onClick={() => setSeed(crypto.getRandomValues(new Uint32Array(1))[0])} title="换一个种子" aria-label="换一个种子"><Dice5 size={16}/></button>
        </div>
        {compose && <div className="mechanic-genes">{catalog.map(g => {
          const available = g.families.includes(family)
          const required = catalog.some(other => genes.includes(other.id) && other.requires?.includes(g.id))
          const label = (key: string) => catalog.find(item => item.id === key)?.name ?? key
          return <div key={g.id} className={available ? '' : 'incompatible'}>
            <label className="studio-check"><input type="checkbox" data-gene={g.id} disabled={!available || required}
              checked={genes.includes(g.id) || required} onChange={e => setGenes(e.target.checked ? [...genes, g.id] : genes.filter(key => key !== g.id))}/>{g.name}</label>
            <details><summary>{available ? required ? '自动依赖' : '机制详情' : '不兼容'}</summary>
              <p>{g.description}</p><small>{g.interface} · 状态含{g.state}。适用{g.families.map(f => families[f]).join('、')}。
                {!!g.requires?.length && '依赖' + g.requires.map(label).join('、') + '。'}测试场景为{g.scenario}。</small>
            </details>
          </div>
        })}</div>}
        <details className="mechanic-params"><summary>规则参数 · {limit} 步上限</summary>
          <div className="studio-fields">{([
            ['最多步数', limit, setLimit, 4, 14], ['门周期', period, setPeriod, 2, 4], ['延迟步数', delay, setDelay, 1, 4], ['换轨秒数', seconds, setSeconds, 5, 120],
          ] as const).map(([name, value, set, min, max]) => <label key={name}>{name}<input type="number" min={min} max={max} value={value} onChange={e => set(+e.target.value)}/></label>)}</div>
          <small>换轨固定为 4 至 10 拍。未选中的机制忽略对应参数。</small>
        </details>
      </fieldset>
      <button className="primary solve-mechanics" disabled={disabled || !valid || !catalog.length} onClick={() => void run()}>
        <Sparkles size={16}/>{teach ? '按教学目标求解' : compose ? '验证组合并生成原型' : '发明并筛选玩法'}</button>
      {pending && <p role="status">{pending}</p>}{error && <p role="alert">{error}</p>}
      {trial?.result.warnings.map(text => <p key={text} role="alert">{text}</p>)}
      {idea && changed && <p role="status">条件已改动，右侧为上次结果，请重新求解。</p>}
      {idea && <><h4><ListChecks size={15}/> 规则验证 · 展开看解法</h4>
        <small>排除了无操作通关、重复单一输入获胜和缺少分支的候选。验证仅针对所列规则及步数。</small>
        {idea.lessons.map((lesson, i) => <Analysis key={idea.fingerprint + i} lesson={lesson} number={i + 1} catalog={catalog} watch={watch}/>)}</>}
    </section>
    <section>
      {idea && trial ? <>
        <div className="studio-row"><h3>{idea.title}</h3>
          {trial.result.ideas.length > 1 && <div className="studio-switch">{trial.result.ideas.map((v, i) => <button key={v.fingerprint} disabled={disabled}
            title={v.title} aria-pressed={i === choice} onClick={() => { setDemo(undefined); setChoice(i) }}>方案 {i + 1}</button>)}</div>}
        </div>
        {demo ? <LessonReplay demo={demo} reset={() => setDemo(undefined)} key={demo.number + demo.label + demo.route}/>
          : <iframe className="mechanic-preview" key={idea.fingerprint} title="独立玩法原型" src={idea.url} sandbox="allow-scripts allow-same-origin" referrerPolicy="no-referrer"/>}
        <div className="studio-actions">
          <button className="secondary" disabled={disabled || changed} onClick={() => onAskFix(
            '将「' + idea.title + '」的机制用于当前项目。' + recipe.intent + '\n' + idea.lessons.map((l, i) =>
              '第 ' + (i + 1) + ' 关 · ' + families[l.family] + ' · ' + l.objective + ' · ' + l.genes.join('、') +
              '。原型验证路线 ' + l.routes.map(s => explain(s.route)).join(' / ')).join('\n') + '\n请在本工程重新验证可达性和已有体验锁。'
          )}>生成迁移草稿</button>
          <button className="primary keep-mechanics" disabled={disabled || changed} onClick={() => void run(true)}><FolderPlus size={15}/> 存为新项目</button>
        </div>
      </> : <div className="mechanic-empty">
        <Dna size={44}/><h3>{teach ? '先设学习目标，再找地图' : '选择机制，试玩组合'}</h3>
        <p>{teach ? '求解时会尝试照搬前关解法。要求等待时，还会禁用等待重新搜索，寻找能绕过要求的路线。'
          : '选择基础机制，叠加回溯、延迟兑现、连击等奖励规则。依赖会自动补齐，不兼容的机制会标明原因。'}</p>
        <small>生成的白盒原型可单独试玩并保留，原工程不变。</small>
      </div>}
    </section>
  </div>
}

export const InventionStudio = (props: StudioProps) => <MechanicStudio {...props}/>
export const LessonStudio = (props: StudioProps) => <MechanicStudio {...props} teach/>
