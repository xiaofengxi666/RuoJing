import { useEffect, useState } from 'react'
import { Play, Save, ShieldCheck } from 'lucide-react'
import { api, errMsg } from '../../api'
import { studioApi } from '../../studio-api'
import { suggestedValue, validValue } from '../../timeline'
import type { components } from '../../generated/creator-api'
import type { GameTuningParameter } from '../../types'
import type { StudioProps } from './StudioDialog'
import { useStudioDraft } from './useStudioDraft'

type Policy = components['schemas']['DirectorPolicy']
const defaultPolicy: Policy = {
  source: 'inspect', threshold: 3, pace: 1, assist: null,
  hints: { clarity: '先看清目标，留意画面中变化的标记。', execution: '放慢操作，观察每次输入后的位置变化。', strategy: '试试另一条路线，或改变操作顺序。' },
}
const signals = { resource: '资源量', challenge: '挑战强度', music: '音乐层次', event: '随机事件频率', story: '剧情触发间隔' }
const reasons = { clarity: '操作很少 · 解释目标', execution: '操作分散 · 提供手法提示', strategy: '反复操作 · 提示替代策略' }

export default function AdaptiveStudio({ project, revision, disabled, onBusy, onChanged, onAskFix }: StudioProps) {
  const [draft, setPolicy] = useStudioDraft<Policy | undefined>('policy', undefined)
  const policy = draft ?? defaultPolicy
  const [installed, setInstalled] = useState(false)
  const [ready, setReady] = useState(false)
  const [confirm, setConfirm] = useState<'install' | 'remove'>()
  const [parameters, setParameters] = useState<GameTuningParameter[]>([])
  const [error, setError] = useState('')
  const [preview, setPreview] = useState<{ url: string; key: string }>()
  const id = project.id
  const causes = policy.aid_causes ?? Object.keys(reasons) as (keyof typeof reasons)[]
  const delay = policy.aid_delay ?? 0
  const param = parameters.find(p => p.id === policy.assist?.id)
  const valid = !!causes.length && Number.isInteger(delay) && delay >= 0 && delay <= 5
    && policy.threshold >= 1 && policy.threshold <= 8 && Number.isInteger(policy.threshold)
    && Object.values(policy.hints).every(text => text.trim())
    && (!policy.assist || param && validValue(param, String(policy.assist.value)))
  const current = !!preview && preview.key === JSON.stringify(policy)

  useEffect(() => {
    const controller = new AbortController()
    void Promise.all([studioApi.director(id, controller.signal), api.gameTuning(id).catch(() => null)]).then(([state, tuning]) => {
      if (controller.signal.aborted) return
      if (state.revision !== revision) throw Error('工程版本已更新，请刷新概览。')
      setInstalled(!!state.installed)
      setPolicy(current => current ?? state.installed ?? defaultPolicy)
      setParameters(tuning?.current_revision === revision ? tuning.parameters : [])
      setReady(true)
    }).catch(reason => { if (!controller.signal.aborted) setError(errMsg(reason)) })
    return () => controller.abort()
  }, [id, revision])

  async function act(action: 'preview' | 'install' | 'remove') {
    if (disabled || !ready || (action !== 'remove' && !valid)) return
    setError(''); onBusy(true)
    try {
      const body = { expected_revision: revision, policy }
      if (action === 'preview') {
        const { url } = await studioApi.audition(id, body)
        setPreview({ url, key: JSON.stringify(policy) })
      } else if (action === 'remove') {
        await studioApi.remove(id, revision)
        onChanged('已移除局内导演，版本历史中保留原版。')
      } else {
        await studioApi.install(id, body)
        onChanged('局内导演已随 Web 工程保存，玩家可自行开启。')
      }
    } catch (reason) { setError(errMsg(reason)); setConfirm(undefined) }
    finally { onBusy(false) }
  }

  return <div className="studio-grid mechanism-studio adaptive-studio">
    <section>
      <div className="studio-row"><h3>适应范围</h3><small>{installed ? '本版已安装' : '本地运行 · 玩家主动开启'}</small></div>
      <fieldset disabled={!ready || disabled || !!confirm}>
        <div className="studio-fields">
          <label>胜负来源<select value={policy.source} onChange={e => setPolicy({ ...policy, source: e.target.value as Policy['source'] })}>
            <option value="inspect">读取局内状态</option><option value="event">接收胜负事件</option>
          </select></label>
          <label>连续失败次数<input type="number" min={1} max={8} value={policy.threshold}
            onChange={e => setPolicy({ ...policy, threshold: +e.target.value })}/></label>
        </div>
        <small>{policy.source === 'inspect' ? '读取 __ruojingInspect 的 phase 或 status，回合结束时也支持 over 搭配 result 的 win 或 lose。两次失败间需回到游戏中。'
          : '游戏每局结束需发出一次 ruojing:outcome 事件。可明确提供原因，优先于操作统计。'}</small>
        {(Object.keys(reasons) as (keyof typeof reasons)[]).map(key => <label key={key}>{reasons[key]}
          <input maxLength={140} value={policy.hints[key]} onChange={e => setPolicy({ ...policy, hints: { ...policy.hints, [key]: e.target.value } })}/>
        </label>)}
        <div className="studio-fields">
          <label>额外辅助<select value={param?.id ?? ''} onChange={e => {
            const selected = parameters.find(p => p.id === e.target.value)
            setPolicy({ ...policy, assist: selected ? { id: selected.id, value: suggestedValue(selected) } : null })
          }}><option value="">不改参数</option>{parameters.map(p => <option key={p.id} value={p.id}>{p.name} · {p.value}</option>)}</select></label>
          {param && <label>辅助值<input type="number" value={policy.assist?.value} min={param.min} max={param.max} step={param.step}
            onChange={e => setPolicy({ ...policy, assist: { id: param.id, value: +e.target.value } })}/></label>}
        </div>
        <details className="director-scope">
          <summary>进阶辅助 · 失败原因与介入时机</summary>
          <div className="studio-stack">
            <label>提示后额外失败几次才允许辅助<input type="number" min="0" max="5" value={delay}
              onChange={e => setPolicy({ ...policy, aid_delay: +e.target.value })}/></label>
            <small>只在下列原因下调整参数和节奏，其他情况保留文字提示。</small>
            {(Object.keys(reasons) as (keyof typeof reasons)[]).map(key => <label key={key} className="studio-check">
              <input type="checkbox" checked={causes.includes(key)} disabled={causes.length === 1 && causes.includes(key)}
                onChange={e => setPolicy({ ...policy, aid_causes: e.target.checked ? [...causes, key] : causes.filter(v => v !== key) })}/>
              {reasons[key]}</label>)}
          </div>
        </details>
        <label>节拍时长建议 ×{policy.pace}<input type="range" min="1" max="1.5" step=".05" value={policy.pace}
          onChange={e => setPolicy({ ...policy, pace: +e.target.value })}/></label>
        <details className="director-signals">
          <summary>游戏联动建议 · {Object.values(policy.signals ?? {}).filter(v => v !== 1).length} 项</summary>
          <div className="studio-stack">
            <small>需要游戏接收 ruojing:adapt 并确认对应字段。倍率 1 表示不干预，玩家可以只看提示。</small>
            {(Object.keys(signals) as (keyof typeof signals)[]).map(key => <label key={key}>
              {signals[key]} ×{policy.signals?.[key] ?? 1}
              <input type="range" min=".5" max="1.5" step=".05" data-modifier={key} value={policy.signals?.[key] ?? 1}
                onChange={e => setPolicy({ ...policy, signals: { ...policy.signals, [key]: +e.target.value } })}/>
            </label>)}
          </div>
        </details>
      </fieldset>
      <small>提示依据操作统计推测。辅助值依赖游戏支持实时调参，节奏仅对接入 ruojing:adapt 的游戏生效。胜利、换关或关闭时恢复。</small>
      {!valid && <p role="alert">请检查失败次数、提示内容和辅助值的范围与步长。</p>}
      {error && <p role="alert">{error}</p>}
      {confirm ? <div className="studio-actions">
        <p>{confirm === 'remove' ? '将移除入口引用与生成的 ruojing-director.js。' : '将更新 index.html 和 ruojing-director.js。'}原版保留在历史中。</p>
        <button className="secondary" disabled={disabled} onClick={() => setConfirm(undefined)}>取消</button>
        <button className="primary director-confirm" disabled={disabled} onClick={() => void act(confirm)}>确认{confirm === 'remove' ? '移除' : '写入'}</button>
      </div> : <div className="studio-actions">
        {installed && <button className="text-button director-remove" disabled={disabled} onClick={() => setConfirm('remove')}>移除</button>}
        <button className="secondary director-preview" disabled={disabled || !ready || !valid} onClick={() => void act('preview')}><Play size={14}/> 预览试玩</button>
        <button className="primary director-install" disabled={disabled || !ready || !valid} onClick={() => setConfirm('install')}><Save size={14}/>{installed ? '更新' : '随游戏保存'}</button>
      </div>}
    </section>
    <section>
      <h3><ShieldCheck size={16}/> 玩家看到的引导</h3>
      {preview ? <>
        {!current && <p role="status">配置有变化，请重新预览。</p>}
        <iframe className="mechanic-preview" title="局内导演预览" key={preview.url} src={preview.url} sandbox="allow-scripts allow-same-origin" referrerPolicy="no-referrer"/>
        <small>在游戏右下角开启局内引导，测试连续失败、重新开始以及关闭后是否还原。</small>
      </> : <div className="mechanic-empty">
        <ShieldCheck size={38}/><h3>仅本局使用，默认关闭</h3>
        <p>玩家开启后，导演在本机统计胜负和重复操作。连续失败 {policy.threshold} 次后按情况提示，满足条件后从第 {policy.threshold + delay} 次起允许辅助。玩家可以只看提示或随时关闭。</p>
        <p>预览使用独立工程副本。保存后重新导出，模块即可随游戏交付。</p>
      </div>}
      <button className="text-button" disabled={disabled} onClick={() => onAskFix(
        '请为当前游戏接入若境局内导演。每局结束派发一次 ruojing:outcome，detail.result 为 won 或 lost，detail.level 为关卡编号。' +
        '监听 ruojing:adapt，用 detail.pace 调整节拍时长。对接所选倍率 ' + JSON.stringify(policy.signals || {}) +
        '，从 detail.modifiers 读取。resource 资源量，challenge 挑战强度，music 音乐层次，event 事件频率，story 剧情触发间隔。' +
        '生效时同步调用 detail.accept?.(字段名)，节拍传 pace。关闭时恢复为 1。支持 __ruojingInspect 和 __ruojingSetTuning。' +
        '请保持玩家主动开启，不联网、不存档，并验证失败、胜利和关闭三个分支。')}>生成游戏接入草稿</button>
    </section>
  </div>
}
