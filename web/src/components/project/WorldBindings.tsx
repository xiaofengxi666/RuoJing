import { useEffect, useState } from 'react'
import { ArrowUpRight, ChevronDown, CodeXml } from 'lucide-react'
import { api, errMsg } from '../../api'
import type { components } from '../../generated/creator-api'
import type { WorldModel } from '../../types'
import { worldContext, worldSources } from '../../world-model'
import type { SourceLocation } from '../canvas/RuntimeEntityTrace'
import { ResourceLink } from '../shared/Resource'
import WorldExperiment from './WorldExperiment'

type Bindings = components['schemas']['WorldBindings']
type Props = {
  pid: string
  model: WorldModel
  nodeId: string
  disabled: boolean
  onChoose: (node: string) => void
  onOpenSource: (source: SourceLocation) => void
}
const labels = {
  expose: '状态导出', write: '写入', read: '读取参数', config: '配置值', key: '按键判断',
  listener: '通用监听，按键待核实', selector: '元素监听',
}

function CheckPair({ data, model }: { data: Bindings; model: WorldModel }) {
  const pair = data.contrast
  if (!pair) return null
  const first = data.transitions[pair.first]
  const action = model.nodes.find(node => node.id === first.action)?.name ?? first.action
  return <aside className="world-check-pair">
    <strong>建议复验 {pair.field}</strong> · {action} · {first.duration_ms} ms · 种子 {pair.seed}
    <small>分组条件中只有 {pair.field} 不同。请复跑并核对其他可能影响结果的因素。</small>
    {[pair.first, pair.second].map(i => {
      const group = data.transitions[i], sample = group.outcomes[0]
      const route = model.routes.find(route => route.id === sample.route)
      return <div key={i}>
        <code>{pair.field}={JSON.stringify(group.context[pair.field])} → {JSON.stringify(sample.after)}</code>
        {route && <ResourceLink target="_blank" href={route.report_url}>{route.name} · 第 {sample.step} 步</ResourceLink>}
      </div>
    })}
  </aside>
}

export default function WorldBindings({ pid, model, nodeId, disabled, onChoose, onOpenSource }: Props) {
  const [open, setOpen] = useState(false)
  const [data, setData] = useState<Bindings>()
  const [error, setError] = useState('')
  useEffect(() => {
    if (!open || disabled) return
    const request = new AbortController()
    setError(''); setData(undefined)
    void api.worldBindings(pid, {
      node_id: nodeId, expected_revision: model.revision, expected_canvas_revision: model.canvas_revision,
    }, request.signal).then(value => {
      if (!request.signal.aborted) setData(value)
    }).catch(reason => { if (!request.signal.aborted) setError(errMsg(reason)) })
    return () => request.abort()
  }, [pid, nodeId, model, disabled, open])

  const state = nodeId.startsWith('state:')
  const names = new Map(model.nodes.map(node => [node.id, node.name]))
  const routes = new Map(model.routes.map(route => [route.id, route]))
  return <section className="world-bindings">
    <button type="button" className="text-button world-binding-open" aria-expanded={open} disabled={disabled}
      onClick={() => setOpen(value => !value)}>
      <CodeXml size={16}/>源码关联{state && '与状态转移'}<ChevronDown size={15}/>
    </button>
    {open && !disabled && (error ? <p role="alert">{error}</p> : !data
      ? <small role="status">正在解析当前版本的脚本…</small> : <>
        <small>以下位置来自静态分析。{state && '可用实际变化中的「定位源码」对比操作和等待。'}</small>
        {data.warnings.map(text => <p className="world-note" key={text}>{text}</p>)}
        {!data.sites.length && <p role="status">没有找到可核对的源码位置。</p>}
        {data.sites.map(site => <div className="world-binding-site" key={`${site.path}:${site.line}:${site.column}:${site.kind}:${site.event}`}>
          <b>{labels[site.kind]}</b>{site.event && <code>{site.event}</code>}
          {site.symbol && <code>{site.symbol}</code>}
          <button type="button" className="text-button" data-site={site.kind}
            onClick={() => onOpenSource({ file: site.path, line: site.line, column: site.column, symbol: site.symbol ?? '' })}>
            {site.path}:{site.line}:{site.column}<ArrowUpRight size={13}/></button>
          {!!site.fields.length && <small>{site.kind === 'write' ? '读取的状态' : '可能影响的状态'}
            {site.fields.map(field => names.has('state:' + field)
              ? <button key={field} className="text-button" type="button" onClick={() => onChoose('state:' + field)}>{field}</button>
              : <code key={field}>{field}</code>)}</small>}
          {!!site.rules.length && <small>涉及规则 {site.rules.join('、')}</small>}
        </div>)}
        {state && <div className="world-transitions">
          <h4>实测状态转移 <small>可比 {data.comparable_count} 次 · 无法判断 {data.unknown_count} 次</small></h4>
          <small>按操作、设备、时长及可读的操作前状态分组。相同条件下仍可能有未记录的差异。</small>
          <CheckPair data={data} model={model}/>
          {!!data.experiments?.length && <WorldExperiment pid={pid} data={data} plans={data.experiments}
            routes={routes} onOpenSource={onOpenSource}/>}
          {!data.transitions.length && <p>暂无可比输入，可录制一次带有此字段的试玩。</p>}
          {data.transitions.map((group, i) => <div key={i} className="world-transition">
            <strong>{names.get(group.action) ?? group.action}</strong> · {group.device === 'mobile' ? '手机' : '桌面'} · {group.duration_ms} ms
            {!!Object.keys(group.context).length && <small>操作前 {worldContext(group)}</small>}
            {!!group.missing.length && <small className="world-clipped">未观测到 {group.missing.join('、')}</small>}
            {group.outcomes.map(result => {
              const route = routes.get(result.route)
              return <div key={`${result.route}:${result.step}`}>
                <code>{JSON.stringify(group.before)} → {JSON.stringify(result.after)}</code> · {result.count} 次
                {route ? <ResourceLink target="_blank" href={route.report_url} title={route.name}>
                  {worldSources[route.source]} · 第 {result.step} 步 <ArrowUpRight size={12}/></ResourceLink>
                  : <small>报告已更新，请刷新图谱</small>}
              </div>
            })}
          </div>)}
        </div>}
      </>)}
  </section>
}
