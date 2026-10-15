import { useState } from 'react'
import { BookOpen, Link, RefreshCw } from 'lucide-react'
import { api, errMsg, fmtTime } from '../../api'
import type { Knowledge, KnowledgeSpace } from '../../types'
import { Failure } from './controls'

export function KnowledgeTopics({ space, selected, onSelect, merged, onMerge }: { space: KnowledgeSpace | null; selected: string; onSelect: (id: string) => void; merged: boolean; onMerge: (value: boolean) => void }) {
  if (!space) return null
  return <section className="knowledge-organization" aria-label="主题目录">
    <header><h3><BookOpen size={16}/>主题目录</h3><label><input type="checkbox" checked={merged} onChange={e => onMerge(e.target.checked)}/>合并相同正文</label></header>
    <p>按制作主题和关键词自动整理。{space.merged_count > 0 ? `${space.record_count} 份资料整理为 ${space.nodes.length} 篇知识，保留各来源与版本。` : '新增或编辑资料后自动更新。'}</p>
    <div className="knowledge-topic-buttons"><button className={selected === 'all' ? 'active' : ''} onClick={() => onSelect('all')}>全部主题</button>{space.topics.filter(topic => topic.documents.length).map(topic => <button key={topic.id} className={selected === topic.id ? 'active' : ''} onClick={() => onSelect(topic.id)}>{topic.name}<small>{topic.documents.length}</small></button>)}</div>
  </section>
}

const states: Record<string, string> = { valid: '有效', broken: '失效', invalid: '格式问题', ambiguous: '目标不唯一', unverified: '未确认', unresolved: '未采集目标', reachable: '可访问' }

export function KnowledgeRelations({ item, items, space, onRead, onChange }: { item: Knowledge; items: Knowledge[]; space: KnowledgeSpace | null; onRead: (item: Knowledge) => void; onChange: () => void }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  if (!space) return null
  const node = space.nodes.find(node => node.members.includes(item.id))
  const peers = node?.members.map(id => items.find(doc => doc.id === id)).filter((doc): doc is Knowledge => !!doc) ?? []
  const links = node ? space.edges.filter(edge => edge.source === node.id || edge.target === node.id) : []
  const report = space.citations.find(report => report.knowledge_id === item.id && report.version === item.version)
  const check = async () => {
    setBusy(true); setError(''); setNotice('')
    try {
      const result = await api.checkKnowledgeCitations(item)
      setNotice(`已检查 ${result.checked} 个外链${result.remaining ? `，另有 ${result.remaining} 个未检查` : ''}。`)
      onChange()
    } catch (e) { setError(errMsg(e)) } finally { setBusy(false) }
  }
  return <section className="knowledge-relations" aria-label="出处、关联与引用检查">
    {peers.length > 1 && <details><summary>{peers.length} 份资料合并为相同正文 · 查看各来源</summary><p>编辑、发布和同步分别作用于各来源；任一正文变化后自动分开。</p>{peers.map(peer => <div className="knowledge-relation" key={peer.id}><button onClick={() => onRead(peer)}>{peer.title} · v{peer.version}</button><span>{peer.source}</span></div>)}</details>}
    {!!links.length && <details><summary>关联文档 · {links.length}</summary>{links.map((edge, index) => {
      const target = items.find(doc => doc.id === (edge.source === node?.id ? edge.target : edge.source))
      return target && <div className="knowledge-relation" key={index}><button onClick={() => onRead(target)}>{target.title}</button><span>{edge.kind === 'citation' ? '文档引用' : '共同关键词，供继续查阅'}</span></div>
    })}</details>}
    {report && <details className="knowledge-citations"><summary><Link size={13}/>引用检查 · {report.references.length} 处引用{report.issues.length ? ` · ${report.issues.length} 个出处问题` : ''}</summary>
      <p>内部检查在文档变化后更新；外链检查不会验证内容真实性。</p>
      {report.issues.map((issue, index) => <p key={index} className="pref-error">{issue.message}</p>)}
      {!report.references.length && <p>正文没有可识别的文档引用。</p>}
      {report.references.map((ref, index) => <div className="knowledge-citation" key={index}><strong>{states[ref.state] || ref.state} · {ref.label}</strong><code>{ref.target}</code><span>{ref.message}{ref.checked_at ? ` · ${fmtTime(ref.checked_at)}` : ''}</span></div>)}
      {!!report.references.some(ref => /^https?:\/\//.test(ref.target)) && <button className="btn small" disabled={busy} onClick={() => void check()}><RefreshCw size={13}/>{busy ? '检查外链中…' : '检查外链可用性'}</button>}
      {notice && <p role="status">{notice}</p>}{error && <Failure error={error}/>}
    </details>}
  </section>
}
