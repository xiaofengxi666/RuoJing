import { useEffect, useRef, useState } from 'react'
import { Footprints, Play, Square, Trash2 } from 'lucide-react'
import { errMsg } from '../../api'
import { studioApi } from '../../studio-api'
import { profiles, outcomes, timingRows, twinAction, twinFindings, twinsDraft } from '../../twin'
import type { StudioProps } from './StudioDialog'
import './twins.css'

export default function TwinStudio({ project, revision, disabled, onBusy, onAskFix, onRecord }: StudioProps) {
  const [data, setData] = useState<Awaited<ReturnType<typeof studioApi.twin>>>()
  const [profile, setProfile] = useState<keyof typeof profiles>('curious')
  const [steps, setSteps] = useState(8)
  const [rounds, setRounds] = useState(1)
  const [running, setRunning] = useState(0)
  const [selected, setSelected] = useState(0)
  const [confirm, setConfirm] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const controller = useRef<AbortController | null>(null)
  const id = project.id
  const samples = data?.habits?.samples ?? 0
  const counts = Object.entries(data?.habits?.actions ?? {}).sort((a, b) => b[1] - a[1])
  const total = counts.reduce((n, [, count]) => n + count, 0)
  const trials = data?.trials ?? []
  const trial = trials[selected]
  const timings = data?.habits && timingRows(data.habits, trials) || []
  const findings = twinFindings(trials)
  const available = ['dsl', 'web'].includes(project.engine) && !!project.preview_url
  const blocked = disabled || data?.revision !== revision || !!running
  const unreadable = !data && !!error
  useEffect(() => {
    const load = new AbortController()
    void studioApi.twin(id, load.signal).then(result => {
      if (!load.signal.aborted) setData(result)
    }).catch(reason => { if (!load.signal.aborted) setError(errMsg(reason)) })
    return () => { load.abort(); controller.current?.abort() }
  }, [id])
  useEffect(() => { if (disabled) controller.current?.abort() }, [disabled])

  async function explore() {
    if (blocked || !available || !Number.isInteger(steps) || steps < 3 || steps > 32) return
    const run = new AbortController()
    controller.current = run
    setError(''); setNotice(''); setSelected(0)
    try {
      for (let i = 1; !run.signal.aborted && (!rounds || i <= rounds); i++) {
        setRunning(i)
        const next = await studioApi.explore(id, { expected_revision: revision, profile, steps }, run.signal)
        if (run.signal.aborted) return
        setData(next); setSelected(0)
      }
      if (!run.signal.aborted) setNotice('本次探索已完成。')
    } catch (reason) {
      if (!run.signal.aborted) setError(errMsg(reason))
    } finally {
      if (controller.current === run) {
        controller.current = null; setRunning(0)
        if (run.signal.aborted) setNotice('已停止，保留已完成的轮次。')
      }
    }
  }

  async function clear() {
    onBusy(true); setError(''); setNotice('')
    try {
      setData(await studioApi.clearTwin(id, revision))
      setConfirm(false); setSelected(0); setProfile('curious'); setNotice('校准统计和探索记录已清除。')
    } catch (reason) { setError(errMsg(reason)) }
    finally { onBusy(false) }
  }

  return <div className="studio-grid twin-studio">
    <section>
      <h3><Footprints size={16}/> 从画面探索</h3>
      <p>根据画面和可用的音量信号选择操作。每轮重新开局，沿用本版去过的画面和试过的操作。仅在本轮结束后读取游戏报告的胜负。</p>
      <fieldset disabled={blocked || confirm || !available}>
        <label>行为策略<select className="twin-profile" value={profile} onChange={e => setProfile(e.target.value as keyof typeof profiles)}>
          {Object.entries(profiles).map(([key, name]) => <option key={key} value={key} disabled={key === 'calibrated' && !samples}>{name}{key === 'calibrated' && !samples && ' · 需要授权样本'}</option>)}
        </select></label>
        <small>{profile === 'curious' ? '优先探索新按键和显眼区域。当前画面试完后，沿实测路径返回还有操作没试过的画面。' : profile === 'calibrated' ? '按授权样本的动作分布、重复倾向、按住时长和间隔模拟。' : '随机增加延迟、按住时长波动与误操作。'}</small>
        <div className="studio-fields">
          <label>每轮最多操作<input type="number" min={3} max={32} value={steps} onChange={e => setSteps(+e.target.value)}/></label>
          <label>运行轮次<select className="twin-rounds" value={rounds} onChange={e => setRounds(+e.target.value)}>
            <option value={1}>一轮</option><option value={3}>三轮</option><option value={0}>持续至停止</option>
          </select></label>
        </div>
      </fieldset>
      {!available && <p>需要可试玩的 Web 或已导出网页的 DSL 项目。</p>}
      {running ? <button className="secondary twin-stop" onClick={() => controller.current?.abort()}><Square size={15}/> 停止探索 · 第 {running} 轮</button>
        : <button className="primary twin-start" disabled={blocked || confirm || !available || steps < 3 || steps > 32 || !Number.isInteger(steps)}
          onClick={() => void explore()}><Play size={15}/>{data?.rounds ? '继续探索' : '开始探索'}</button>}
      <small>连续 8 步未测到变化会提前换局。关闭或切换工具即停止。截图和输入派发会使实际间隔更长。画面可能因动画发生变化，结果仅用于设计排查，不能推算真人留存。</small>
      {notice && <p role="status">{notice}</p>}{error && <p role="alert">{error}</p>}
      <div className="studio-row"><h4>真人校准 · {samples} 段</h4>
        {available && <button className="text-button" disabled={blocked || confirm} onClick={onRecord}>去时光机录制</button>}
      </div>
      {samples ? <>
        <p>{total} 次操作 · 连续重复 {data?.habits?.repeats} 次 · 本项目各版本共享操作统计</p>
        {counts.slice(0, 5).map(([action, n]) => <div className="twin-bar" key={action}>
          <span>{twinAction(action)}</span><progress value={n} max={total}/><b>{n}</b>
        </div>)}
        {timings.length ? <details className="twin-timing">
          <summary>分动作时长 · 已区分 {timings.reduce((sum, row) => sum + row.count, 0)} / {total} 次</summary>
          <small>按最近的时长档统计。下方对照最近六轮中采用当前样本校准的模拟操作，次数取决于轮数和步数。</small>
          {timings.map(row => <div key={row.key}>
            <strong>{twinAction(row.key)}</strong>
            <span>授权样本　{row.observed}</span>
            <span>模拟按住　{row.simulated || '尚无对应操作'}</span>
          </div>)}
        </details> : <small>旧样本只记录了整体按住时长。新增样本后，已有分项统计的动作会采用各自的时长分布。</small>}
      </> : <small>在时光机停止录制后，展开「用这段真人试玩校准玩家分身」。获得试玩者同意后保存统计。</small>}
      {!!(unreadable || samples || data?.rounds) && (confirm ? <div className="studio-actions">
        <p>将清除本项目全部校准统计和分身探索记录，无法撤销。</p>
        <button className="secondary" disabled={disabled || !!running} onClick={() => setConfirm(false)}>取消</button>
        <button className="primary" disabled={disabled || !!running} onClick={() => void clear()}>确认清除</button>
      </div> : <button className="text-button" disabled={disabled || !!running} onClick={() => setConfirm(true)}><Trash2 size={14}/> 清除统计与记录</button>)}
    </section>
    <section>
      <div className="studio-stats">
        <span>本版探索<strong>{data?.rounds ?? 0} 轮</strong></span>
        <span>识别画面<strong>{data?.screens ?? 0} 类</strong></span>
        <span>本轮新画面<strong>{trial?.steps.filter(s => s.novel).length ?? 0} 类</strong></span>
      </div>
      {trial ? <>
        <label>最近六轮<select value={selected} onChange={e => setSelected(+e.target.value)}>
          {trials.map((item, i) => <option value={i} key={item.seed}>第 {(data?.rounds ?? 0) - i} 轮 · {profiles[item.profile]} · {outcomes[item.outcome]}</option>)}
        </select></label>
        <img alt="模拟玩家最后看到的画面" src={'data:image/jpeg;base64,' + trial.picture}/>
        <small>种子 {trial.seed} · {trial.steps.length} 步 · {trial.stop === 'stuck' ? '长时间无变化' : '已到操作上限'} · 当时有 {trial.samples} 段样本</small>
        <ol>{trial.steps.map((step, i) => <li key={i}>
          <strong>{i + 1}. {twinAction(step.action)}</strong><small>计划间隔 {step.gap_ms} / 按 {step.hold_ms} ms</small>
          <span>{step.via_memory && '沿旧路 · '}{step.novel ? '新画面' : step.changed ? '有变化' : '未测到变化'}{step.sound ? ' · 有声' : ''}</span>
        </li>)}</ol>
        {!!findings.length && <div className="twin-findings">
          <h4>最近 {trials.length} 轮的排查线索</h4>
          {findings.map(line => <p key={line}>{line}</p>)}
          <small>来自模拟操作。画面分组、背景动画和采样间隔均可能影响结果，需实际试玩确认。</small>
        </div>}
        <button className="secondary" disabled={blocked} onClick={() => onAskFix(twinsDraft([trial]))}>用所选轮次生成排查草稿</button>
        {trials.length > 1 && <button className="text-button" disabled={blocked}
          onClick={() => onAskFix(twinsDraft(trials))}>汇总最近 {trials.length} 轮生成草稿</button>}
      </> : <p>无需已有路线。开始后将显示实际浏览器画面、每步输入和视听变化。</p>}
    </section>
  </div>
}
