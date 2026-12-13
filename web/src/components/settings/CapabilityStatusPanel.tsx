import { useEffect, useState } from 'react'
import { api, errMsg } from '../../api'
import type { CapabilityInventory, CapabilityStatus } from '../../types'
import { Failure, Group, Loading } from './controls'

const operations: Record<string, string> = {
  chat: '对话', tools: '工具调用', vision: '图像理解', generate: '生成资产', speech: '语音合成',
  text_to_3d: '文生 3D', image_to_3d: '图生 3D', animate: '绑骨动画',
  text_to_video: '文生视频', image_to_video: '图生视频',
  model: '建模', inspect: '模型检查', views: '渲染视图',
  list_tools: '发现工具', call_tool: '调用工具',
  sprites: '精灵图', merge_clips: '动画合并', contact_sheet: '动画总览图', validate: '校验', run: '运行', export: '导出',
  connection_test: '连接测试',
}
const connections = { unknown: '未验证 / 已过期', reachable: '近期可连接', unreachable: '近期连接失败', not_required: '本机，无需远端连接' }

function Execution({ item }: { item: CapabilityStatus }) {
  const last = item.last_execution
  if (!last) return <>暂无执行记录</>
  return <>
    <strong>{last.uncertain ? '结果待核对' : { succeeded: '最近调用成功', failed: '最近调用失败', cancelled: '已取消等待' }[last.status]}</strong>
    <small>{operations[last.operation] ?? last.operation}{last.target ? ` · ${last.target}` : ''} · {last.elapsed_ms} ms</small>
    <small>{new Date(last.finished_at).toLocaleString()}</small>
    {last.error_code && <small>{last.error_code}</small>}
    {last.artifacts.length > 0 && <small>{last.artifacts.length} 项产物</small>}
  </>
}

export default function CapabilityStatusPanel({ refreshKey }: { refreshKey: string }) {
  const [data, setData] = useState<CapabilityInventory | null>(null)
  const [error, setError] = useState('')
  const [version, setVersion] = useState(0)
  const [loading, setLoading] = useState(true)
  useEffect(() => {
    let active = true
    setLoading(true); setError(''); setData(null)
    api.capabilityStatus().then(value => { if (active) setData(value) })
      .catch(e => { if (active) setError(errMsg(e)) })
      .finally(() => { if (active) setLoading(false) })
    return () => { active = false }
  }, [version, refreshKey])
  return <Group title="能力与执行状态" description="按已保存配置显示。连接观察有效期为 5 分钟；最近结果仅代表对应调用，项目交付仍以 QA 为准。"
    aside={<button className="btn" disabled={loading} onClick={() => setVersion(v => v + 1)}>刷新状态</button>}>
    {loading && <Loading/>}
    {error && <Failure error={error} retry={() => setVersion(v => v + 1)}/>}
    {data && <div className="capability-status-table"><table>
      <thead><tr><th scope="col">能力</th><th scope="col">配置与连接</th><th scope="col">操作支持</th><th scope="col">最近执行结果</th></tr></thead>
      <tbody>{data.capabilities.map(item => <tr key={item.id}>
        <th scope="row">{item.name}</th>
        <td data-label="配置与连接"><strong className="capability-config" data-configured={item.configured}>{item.configured ? '已配置' : '未配置完整'}</strong><small>{connections[item.connection]}</small></td>
        <td data-label="操作支持">{Object.entries(item.operations).map(([key, value]) => <small key={key}>{operations[key] ?? key}：{value === null ? '未声明' : value ? '支持' : '不支持'}</small>)}
          {item.targets && <details><summary>平台先决条件</summary>{Object.entries(item.targets).map(([target, state]) => <div key={target}>
            <strong>{target.toUpperCase()}</strong>{Object.entries(state.actions).map(([action, ready]) => <small key={action}>{operations[action]}：{ready ? '已就绪' : '未就绪'}</small>)}<small>{state.detail}</small>
          </div>)}</details>}
        </td>
        <td data-label="最近执行结果"><Execution item={item}/></td>
      </tr>)}</tbody>
    </table></div>}
    <p className="pref-hint">刷新只读取状态，不发送生成请求。记录保留至后台重启；修改服务配置后，旧配置的结果不再用于当前状态。停止等待远端任务不等于服务商已取消任务。</p>
  </Group>
}
