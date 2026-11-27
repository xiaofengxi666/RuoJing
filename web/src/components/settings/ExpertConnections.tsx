import { useEffect, useState } from 'react'
import { LoaderCircle, Zap } from 'lucide-react'
import { api, errMsg } from '../../api'
import type { ExpertConnection, ModelProtocol, Role } from '../../types'
import { protocolHints, protocolOptions } from '../../model-protocols'
import { Failure, Field, Group, Secret } from './controls'

export default function ExpertConnections({ rows, onChange }: { rows: ExpertConnection[]; onChange: (rows: ExpertConnection[]) => void }) {
  const [roles, setRoles] = useState<Role[]>([])
  const [error, setError] = useState('')
  const [selected, setSelected] = useState('')
  const [testing, setTesting] = useState('')
  const [testMessages, setTestMessages] = useState<Record<string, string>>({})
  useEffect(() => {
    let active = true
    api.roles().then(items => { if (active) setRoles(items) }).catch(reason => { if (active) setError(errMsg(reason)) })
    return () => { active = false }
  }, [])
  const options = new Map(roles.map(role => [role.id, role.name]))
  options.set('agent', '单智能体')
  const available = [...options].filter(([id]) => !rows.some(row => row.role === id))
  const next = available.find(([id]) => id === selected)?.[0] ?? available[0]?.[0] ?? ''
  const update = (role: string, patch: Partial<ExpertConnection>) => {
    setTestMessages(current => ({ ...current, [role]: '' }))
    onChange(rows.map(row => row.role === role ? { ...row, ...patch } : row))
  }
  const test = async (row: ExpertConnection) => {
    setTesting(row.role)
    setTestMessages(current => ({ ...current, [row.role]: '' }))
    try {
      const result = await api.testModel({ ...row, role: row.role })
      setTestMessages(current => ({ ...current, [row.role]: `连接成功 · ${result.model} · ${result.latency_ms} ms` }))
    } catch (reason) {
      setTestMessages(current => ({ ...current, [row.role]: errMsg(reason) }))
    } finally {
      setTesting('')
    }
  }
  return <Group title="专家独立连接" description="为专家的规划或制作请求单独指定协议、服务地址和模型。画布显式模型和专家团混合模式优先，摘要与视觉工具使用各自的设置。">
    {error && <Failure error={error}/>}
    {rows.map(row => <fieldset key={row.role} className="pref-fieldset" disabled={testing === row.role}>
      <legend>{options.get(row.role) ?? row.role}</legend>
      <div className="pref-form-grid">
        <Field label="专家模型协议"><select value={row.protocol ?? 'openai'} onChange={event => update(row.role, { protocol: event.target.value as ModelProtocol })}>
          {protocolOptions.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
        </select></Field>
        <Field label="专家服务地址" hint={protocolHints[row.protocol ?? 'openai']}><input value={row.base_url} onChange={event => update(row.role, { base_url:event.target.value, api_key:row.api_key === '***' ? '' : row.api_key })}/></Field>
        <Field label="专家模型名"><input value={row.model} maxLength={200} onChange={event => update(row.role, { model:event.target.value })}/></Field>
        <Field label="专家 API Key" hint="本机服务可留空。"><Secret value={row.api_key} onChange={api_key => update(row.role, {api_key})}/></Field>
      </div>
      <div className="pref-test">
        <button type="button" className="btn" disabled={!!testing || !row.base_url.trim() || !row.model.trim()}
          onClick={() => void test(row)}>
          {testing === row.role ? <LoaderCircle className="spin" size={15}/> : <Zap size={15}/>}测试连接
        </button>
        {testMessages[row.role] && <small role="status">{testMessages[row.role]}</small>}
      </div>
      <button type="button" className="btn" disabled={testing === row.role} onClick={() => onChange(rows.filter(item => item.role !== row.role))}>恢复默认连接</button>
    </fieldset>)}
    {!!available.length && <div className="pref-test"><select aria-label="选择连接的专家" value={next} onChange={event => setSelected(event.target.value)}>
      {available.map(([id, name]) => <option key={id} value={id}>{name}</option>)}
    </select><button type="button" className="btn" onClick={() => onChange([...rows, { role:next, model:'', base_url:'', api_key:'' }])}>添加专家连接</button></div>}
  </Group>
}
