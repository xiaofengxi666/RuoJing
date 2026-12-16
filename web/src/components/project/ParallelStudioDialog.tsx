import { useEffect, useRef, useState } from 'react'
import { ArrowLeft, Columns3, GitMerge, LoaderCircle, RotateCcw, ShieldCheck } from 'lucide-react'
import { api, errMsg } from '../../api'
import type { CoPlayVariants, GameTuning, RecordedPlayEvent, WorldModel } from '../../types'
import { seedNumber, stageSize, type Adopted, type Demonstration, type Reading, type StageReplay } from '../../parallel-play'
import Modal from '../shared/Modal'
import CoPlayStage from './CoPlayStage'
import FusionDialog from './FusionDialog'
import RuleTimeline from './RuleTimeline'
import './parallel-studio.css'

type Props = {
  pid: string; model: WorldModel; tuning: GameTuning | null; disabled: boolean; focusId?: string
  onClose: () => void; onBack: () => void; onRecord?: () => void
  onAskFix?: (text: string) => void; onAdopted: Adopted; onSaved: (name: string) => void
}
type Scene = { id: string; seed: number; replay: StageReplay }
const fromStart = (events: RecordedPlayEvent[] = [], candidate = 1): StageReplay =>
  ({ routes: [events], candidate, active: 0, cursor: null })

export default function ParallelStudioDialog({ pid, model, tuning, focusId, disabled, onClose, onBack, onRecord, onAdopted, onSaved, onAskFix }: Props) {
  const [scene, setScene] = useState<Scene>(() => ({
    id: tuning?.parameters.find(item => 'tuning:' + item.id === focusId)?.id ?? tuning?.parameters[0].id ?? '',
    seed: 123, replay: fromStart(),
  }))
  const resume = useRef<StageReplay>(null)
  const [parameter, setParameter] = useState(scene.id)
  const [seed, setSeed] = useState(String(scene.seed))
  const [loaded, setLoaded] = useState<{ scene: Scene; build: CoPlayVariants }>()
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const [added, setAdded] = useState(0)
  const [fusion, setFusion] = useState<{ take?: Demonstration }>()
  const [timeline, setTimeline] = useState<{ events: RecordedPlayEvent[]; snapshot: Reading }>()
  const build = loaded?.scene === scene ? loaded.build : undefined
  const stale = disabled || (!!tuning && tuning.current_revision !== model.revision)
  const dirty = parameter !== scene.id || seedNumber(seed) !== scene.seed

  useEffect(() => {
    if (!tuning || stale || fusion || timeline || !scene.id || build) return
    const request = new AbortController()
    setError('')
    void api.coPlayVariants(pid, { expected_revision: model.revision, parameter_id: scene.id }, request.signal).then(result => {
      if (request.signal.aborted) return
      if (result.revision !== model.revision || result.parameter.id !== scene.id || result.versions.length < 2) {
        throw Error('参数版本与工程不一致，请刷新世界模型。')
      }
      setLoaded({ scene, build: result }); setAdded(0)
    }).catch(reason => { if (!request.signal.aborted) setError(errMsg(reason)) })
    return () => request.abort()
  }, [pid, model.revision, scene, tuning, stale, fusion, timeline, build])

  function start(replay: RecordedPlayEvent[] = [], candidate = 1) {
    const value = seedNumber(seed)
    if (value === null || !parameter) return
    setError('')
    setScene({ id: parameter, seed: value, replay: fromStart(replay, candidate) })
  }

  function openFusion(take?: Demonstration) {
    setScene({ ...scene, replay: resume.current ?? scene.replay })
    setFusion({ take })
  }

  if (timeline) return <RuleTimeline pid={pid} revision={model.revision} seed={scene.seed}
    parallel={timeline.snapshot} events={timeline.events} marks={[]} clipped={false} elapsed={0}
    viewport={stageSize} disabled={stale || dirty} tuning={tuning}
    onBack={() => setTimeline(undefined)} onClose={onClose} onAskFix={onAskFix}/>

  if (fusion && tuning) return <FusionDialog pid={pid} model={model} tuning={tuning} disabled={stale}
    initial={fusion.take} onClose={onClose} onBack={() => setFusion(undefined)}
    onRecord={onRecord} onAdopted={onAdopted} onAskFix={onAskFix}/>

  return <Modal wide className="parallel-studio" title={<><Columns3 size={19}/> 平行宇宙 <small>现场试玩</small></>}
    onClose={() => { if (!saving) onClose() }}
    headerActions={tuning && <button type="button" className="text-button parallel-existing" disabled={stale || saving || dirty}
      title="选择已有路线或查看上次结果，返回时会重新回放现场操作" onClick={() => openFusion()}><GitMerge size={15}/> 四组融合</button>}>
    {stale && <p role="alert">工程已更新或正在制作。请重新加载稳定版本后再试。</p>}
    {!tuning ? <section className="parallel-empty"><Columns3 size={30}/><h3>先让游戏支持参数对照</h3>
      <p>Web 游戏需从 index.html 启动，加载根目录的 tuning.json，并用 __ruojingInspect() 提供可读状态。</p>
      {onAskFix && <button className="secondary" type="button" disabled={stale} onClick={() => onAskFix(
        '请为当前 Web 游戏接入若境的调参和只读试玩协议。让 index.html 启动时实际加载根目录 tuning.json，暴露至少四项有意义的玩法参数，保持默认玩法不变。用 window.__ruojingInspect() 返回胜负与进度等可复现的状态。请用原路线回归，并说明哪些参数可用于平行试玩。'
      )}>生成接入草稿</button>}</section> : <>
      <div className="parallel-config">
        <label>对照参数<select value={parameter} disabled={saving || stale} onChange={event => setParameter(event.target.value)}>
          {tuning.parameters.map(item => <option key={item.id} value={item.id}>{item.name} · {item.value}{item.unit}</option>)}
        </select></label>
        <label>随机种子<input value={seed} maxLength={10} inputMode="numeric" aria-invalid={seedNumber(seed) === null}
          onChange={event => setSeed(event.target.value)} disabled={saving || stale}/></label>
        <button type="button" className={dirty ? 'primary' : 'secondary'} disabled={stale || saving || seedNumber(seed) === null}
          onClick={() => start()}><RotateCcw size={15}/>{dirty ? '载入新对照' : '重新开始'}</button>
        <div className="parallel-revision"><small title={model.revision}>版本 {model.revision.slice(0, 8)}</small>
          <span><ShieldCheck size={15}/>{build ? build.guard_count + added : '…'} 条回归要求</span>
        </div>
      </div>
      {seedNumber(seed) === null && <p role="alert">种子需为 0 至 4294967295 的整数。</p>}
      {dirty && <p className="parallel-hint">载入后会清空本局。以下仍是上次载入的版本。
        <button className="text-button" type="button" onClick={() => { setParameter(scene.id); setSeed(String(scene.seed)) }}>取消更改</button></p>}
      {error && <p role="alert">{error}</p>}
      {!stale && !build && !error && <p role="status" className="parallel-empty"><LoaderCircle size={18} className="spin"/> 正在创建各个版本的只读副本…</p>}
      {build && <CoPlayStage pid={pid} build={build} seed={scene.seed} replay={scene.replay} resume={resume}
        disabled={stale || dirty || saving} onSaving={setSaving} onReplay={start} onAskFix={onAskFix} onAdopted={onAdopted}
        onSaved={(name, replaced) => { if (!replaced) setAdded(value => value + 1); onSaved(name) }}
        onFusion={openFusion} onTimeline={(events, snapshot) => {
          setScene({ ...scene, replay: { ...(resume.current ?? scene.replay), paused: true } })
          setTimeline({ events, snapshot })
        }}/>}
    </>}
    <div className="parallel-tail">
      <button type="button" className="text-button" disabled={saving} onClick={onBack}><ArrowLeft size={14}/> 世界模型</button>
      <small>仅在本机预演。固定种子无法消除计时或物理漂移，保存后仍需正式验收。</small>
    </div>
  </Modal>
}
