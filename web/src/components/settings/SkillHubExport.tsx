import { useConfirm } from '../shared/ConfirmDialog'
import { useEffect, useState } from 'react'
import { Download, ExternalLink } from 'lucide-react'
import { api, errMsg } from '../../api'
import type { SkillFields } from '../../types'
import type { MarketConfig } from '../../skill-market'
import { marketApi } from '../../skill-market-api'
import { Failure, Field } from './controls'
import './skill-market.css'

export default function SkillHubExport({ skill, disabled }: { skill: SkillFields; disabled: boolean }) {
  const confirm = useConfirm()
  const [slug, setSlug] = useState(() => skill.name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 64).replace(/-+$/g, ''))
  const [author, setAuthor] = useState('')
  const [version, setVersion] = useState('1.0.0')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [market, setMarket] = useState<MarketConfig | null>(null)
  const [assetId, setAssetId] = useState('')
  const [visibility, setVisibility] = useState<'public' | 'private'>('public')
  const [versionDesc, setVersionDesc] = useState('')
  useEffect(() => { marketApi.config().then(setMarket).catch(() => {}) }, [])
  const valid = /^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(slug.trim())
    && !/^(con|prn|aux|nul|com[1-9]|lpt[1-9])$/.test(slug.trim())
    && !!author.trim() && /^[0-9]+\.[0-9]+\.[0-9]+$/.test(version.trim())
    && !!skill.name.trim() && !!skill.description.trim() && !!skill.instructions.trim()
  const download = async () => {
    if (busy || disabled || !valid) return
    setBusy(true); setError(''); setNotice('')
    const filename = `${slug.trim()}-${version.trim()}.zip`
    try {
      const blob = await api.exportSkillHub({ skill, slug: slug.trim(), author: author.trim(), version: version.trim() })
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a'); link.href = url; link.download = filename; link.click()
      window.setTimeout(() => URL.revokeObjectURL(url), 60000)
      setNotice(`已生成 ${filename}，可在 Agentic Hub 发布。`)
    } catch (e) { setError(errMsg(e)) } finally { setBusy(false) }
  }
  const publish = async () => {
    if (busy || disabled || !valid) return
    setBusy(true); setError(''); setNotice('')
    try {
      const connection = await marketApi.config()
      setMarket(connection)
      if (!connection.api_key) throw new Error('请先在“在线市场 → 市场连接”中登录。')
      const target = assetId.trim() ? '更新资产 ' + assetId.trim() : '创建新资产'
      if (!await confirm('将当前编辑器中的技能指令发布到 ' + connection.base_url + '？\n' + target + '\n版本：' + version.trim() + '\n可见性：' + (visibility === 'public' ? '公开' : '私有') + '\n仅发送当前指令和填写的发布信息，不附带工程或运行记录。')) return
      const result = await marketApi.publish({
        skill, slug: slug.trim(), author: author.trim(), version: version.trim(), market_url: connection.base_url,
        asset_id: assetId.trim(), visibility, version_desc: versionDesc.trim(),
      })
      const id = result.asset_id || result.plugin_id || ''
      if (id) setAssetId(id)
      setNotice('市场已接收版本 ' + result.version + (id ? '，资产 ID：' + id : '') + '。可在“在线市场 → 我的发布”查看审核与上线状态。')
    } catch (e) { setError(errMsg(e)) } finally { setBusy(false) }
  }
  return <details className="skillhub-export">
    <summary>导出或发布 Agentic Hub 技能包</summary>
    <p className="pref-hint">将当前指令打包为可分享的 Skill。需要的参考文件和工具，请在发布前补齐。</p>
    <fieldset disabled={busy || disabled} className="pref-fieldset">
      <div className="pref-form-grid">
        <Field label="发布标识" hint="最多 64 个小写英文字母、数字或单个连接号，例如 web-game-qa。">
          <input value={slug} maxLength={64} placeholder="web-game-qa" onChange={e => { setSlug(e.target.value); setNotice('') }}/>
        </Field>
        <Field label="作者署名"><input value={author} maxLength={80} placeholder="你的名字或团队名" onChange={e => { setAuthor(e.target.value); setNotice('') }}/></Field>
      </div>
      <Field label="发布版本" hint="使用三段数字，例如 1.0.0；独立于若境内的编辑版本。"><input value={version} maxLength={32} onChange={e => { setVersion(e.target.value); setNotice('') }}/></Field>
      <div className="pref-actions">
        <button type="button" className="btn" disabled={!valid || busy || disabled} onClick={() => void download()}><Download size={14}/>{busy ? '正在打包…' : '下载 Skill ZIP'}</button>
        <a href="https://agentichub.openjiuwen.com/" target="_blank" rel="noreferrer">打开 Agentic Hub<ExternalLink size={12}/></a>
      </div>
      <div className="market-publish">
        <p className="pref-hint">发布目标：{market?.base_url || '在在线市场中配置'}。发布当前编辑器内容；需要附带脚本或参考文件的技能，请下载 ZIP 后补齐并通过市场网站发布。</p>
        <Field label="可见性"><select value={visibility} onChange={e => setVisibility(e.target.value as 'public' | 'private')}><option value="public">公开发布</option><option value="private">私有资产</option></select></Field>
        <Field label="已有资产 ID（首次发布留空）" hint="发布自己已有资产的新版本时填写，可在“我的发布”详情中查看。"><input value={assetId} maxLength={200} onChange={e => setAssetId(e.target.value)} placeholder="首次发布留空"/></Field>
        <Field label="版本说明"><textarea value={versionDesc} maxLength={2000} rows={2} onChange={e => setVersionDesc(e.target.value)}/></Field>
        <div className="pref-actions"><button type="button" className="btn primary" disabled={!valid || busy || disabled} onClick={() => void publish()}>{busy ? '处理中…' : '发布到在线市场'}</button></div>
      </div>
    </fieldset>
    {error && <Failure error={error}/>}
    {notice && <p className="pref-notice" role="status">{notice}</p>}
  </details>
}
