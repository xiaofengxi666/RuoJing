import { useConfirm } from '../shared/ConfirmDialog'
import { useCallback, useEffect, useRef, useState } from 'react'
import { Blocks, Download, ExternalLink, Puzzle, RefreshCw, Search, Settings2, Users } from 'lucide-react'
import { api, errMsg } from '../../api'
import { useMeta } from '../../meta'
import { engineOptions } from '../../ui'
import type { EngineId, Skill } from '../../types'
import { MARKET_EXPERTS, MARKET_PLUGINS, MARKET_SKILLS, installedMarketAsset, marketStatus, marketTypeLabel, marketVersion, marketVersions } from '../../skill-market'
import type { MarketAccount, MarketAsset, MarketConfig, MarketEquipment, MarketInstalled, MarketKind, MarketPage, MarketPreview, MarketUpdate } from '../../skill-market'
import { marketApi, saveMarketBlob } from '../../skill-market-api'
import { roleFitsTeam } from '../../team-roster'
import type { CapabilityView } from '../../workspace-routes'
import { MarketNavigation } from '../ecosystem/ExtensionNavigation'
import Modal from '../shared/Modal'
import { Failure, Field, Loading, Secret, useUnsaved } from './controls'
import './skill-market.css'

const markets = {
  skill: { label: '技能', tab: 'skills', types: MARKET_SKILLS, initial: 'skill', description: '预览技能、安装社区制作方法或检查更新。' },
  expert: { label: '专家', tab: 'experts', types: MARKET_EXPERTS, initial: 'agent-template', description: '预览专家与专家团，为成员选择若境角色后导入团队。' },
  plugin: { label: '插件', tab: 'plugins', types: MARKET_PLUGINS, initial: 'agent-plugin', description: '浏览社区插件和连接器，预览并安装兼容的插件包。' },
} as const

function initialRoles(members: MarketEquipment['members'], available: string[]) {
  const used = new Set<string>()
  const hasLeader = members.some(member => member.lead)
  return members.map(member => {
    const preferred = member.lead ? ['producer'] : ['designer', 'architect', 'qa']
    const id = [...preferred, ...available].find(role =>
      available.includes(role) && !used.has(role) && (role !== 'producer' || member.lead || !hasLeader)) ?? ''
    used.add(id)
    return id
  })
}

type Props = { scope: MarketKind; onNavigate: (view: CapabilityView) => void }

export default function SkillMarket({ scope, onNavigate }: Props) {
  const confirm = useConfirm()
  const market = markets[scope]
  const Icon = scope === 'expert' ? Users : scope === 'skill' ? Blocks : Puzzle
  const { engines, roles, settings } = useMeta()
  const defaultEngine = settings?.creation.engine ?? 'web'
  const [config, setConfig] = useState<MarketConfig | null>(null)
  const [saved, setSaved] = useState<MarketConfig | null>(null)
  const [account, setAccount] = useState<MarketAccount | null>(null)
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const [mode, setMode] = useState<'browse' | 'installed' | 'mine'>('browse')
  const [query, setQuery] = useState('')
  const [keyword, setKeyword] = useState('')
  const [kind, setKind] = useState<string>(market.initial)
  const [order, setOrder] = useState('install_count')
  const [page, setPage] = useState(1)
  const [result, setResult] = useState<MarketPage | null>(null)
  const [refresh, setRefresh] = useState(0)
  const [loading, setLoading] = useState(false)
  const [updates, setUpdates] = useState<MarketUpdate[]>([])
  const [loginId, setLoginId] = useState('')
  const [loginUrl, setLoginUrl] = useState('')
  const [selected, setSelected] = useState<MarketAsset | null>(null)
  const [version, setVersion] = useState('')
  const [detail, setDetail] = useState<MarketAsset | null>(null)
  const [preview, setPreview] = useState<(MarketPreview & { expected_version?: number }) | null>(null)
  const [equipment, setEquipment] = useState<MarketInstalled[] | null>(null)
  const [skills, setSkills] = useState<Skill[]>([])
  const [equipmentError, setEquipmentError] = useState('')
  const [expertEngine, setExpertEngine] = useState<EngineId>(defaultEngine)
  const [memberRoles, setMemberRoles] = useState<string[]>([])
  const [modalError, setModalError] = useState('')
  const queryId = useRef(0)
  const loginRef = useRef('')
  const dirty = !!config && !!saved && JSON.stringify(config) !== JSON.stringify(saved)
  useUnsaved(dirty, true)
  const loadConfig = useCallback(async () => {
    try { const value = await marketApi.config(); setConfig(value); setSaved(value) } catch (e) { setError(errMsg(e)) }
  }, [])
  useEffect(() => { void loadConfig() }, [loadConfig])
  const loadEquipment = useCallback(async () => {
    setEquipmentError('')
    try {
      if (scope === 'skill') { setSkills(await api.skills()); setEquipment([]) }
      else setEquipment(await (scope === 'expert' ? api.teams() : api.plugins()))
    } catch (e) {
      setEquipmentError(errMsg(e))
    }
  }, [scope])
  useEffect(() => { void loadEquipment() }, [loadEquipment])
  useEffect(() => () => { if (loginRef.current) void marketApi.cancelLogin(loginRef.current).catch(() => {}) }, [])
  useEffect(() => {
    if (!loginId) return
    let active = true
    let timer: ReturnType<typeof setTimeout>
    const poll = async () => {
      try {
        const status = await marketApi.loginStatus(loginId)
        if (!active) return
        if (status.status === 'waiting' || status.status === 'exchanging') { timer = setTimeout(() => void poll(), 1000); return }
        setLoginId(''); loginRef.current = ''; setLoginUrl('')
        if (status.status === 'complete') {
          setAccount(status.account); setNotice('市场登录成功'); await loadConfig(); setRefresh(n => n + 1)
        } else setError(status.error || '市场登录未完成')
      } catch (e) { if (active) { setError(errMsg(e)); setLoginId(''); setLoginUrl('') } }
    }
    void poll()
    return () => { active = false; clearTimeout(timer) }
  }, [loginId, loadConfig])
  useEffect(() => {
    const identity = ++queryId.current
    if (!saved || mode === 'installed') { setLoading(false); return }
    setLoading(true); setResult(null); setError('')
    marketApi.search({ keyword, plugin_type: kind, order_by: order, page: String(page), page_size: '12', mine: String(mode === 'mine') })
      .then(data => { if (queryId.current === identity) setResult(data) })
      .catch(e => { if (queryId.current === identity) setError(errMsg(e)) })
      .finally(() => { if (queryId.current === identity) setLoading(false) })
    return () => { queryId.current++ }
  }, [saved, keyword, kind, order, page, mode, refresh])
  useEffect(() => {
    let active = true
    setDetail(null); setPreview(null); setModalError('')
    if (selected && version) marketApi.detail(selected.asset_id, version).then(value => { if (active) setDetail(value) })
      .catch(e => { if (active) setModalError(errMsg(e)) })
    return () => { active = false }
  }, [selected, version])

  const saveConnection = async () => {
    if (!config) return
    const value = await marketApi.configure(config)
    setConfig(value); setSaved(value); setAccount(null); setUpdates([]); setSelected(null)
    return value
  }
  const act = async (action: () => Promise<void>) => {
    if (busy) return
    setBusy(true); setError(''); setNotice('')
    try { await action() } catch (e) { setError(errMsg(e)) } finally { setBusy(false) }
  }
  const login = async () => {
    await saveConnection()
    const attempt = await marketApi.login()
    loginRef.current = attempt.id; setLoginId(attempt.id); setLoginUrl(attempt.url)
    if (window.ruojing?.openUrl) await window.ruojing.openUrl(attempt.url)
    else window.open(attempt.url, '_blank', 'noopener,noreferrer')
    setNotice('请在市场页面完成登录，然后返回若境。')
  }
  const openAsset = (asset: MarketAsset) => {
    setSelected(asset); setVersion(marketVersion(asset)); setDetail(null); setPreview(null); setModalError('')
    setExpertEngine(defaultEngine); setMemberRoles([])
  }
  const modalAction = async (action: () => Promise<void>) => {
    if (busy) return
    setBusy(true); setModalError('')
    try { await action() } catch (e) { setModalError(errMsg(e)) } finally { setBusy(false) }
  }
  const local = saved ? skills.filter(item => !item.plugin_id && item.marketplace?.market_url === saved.base_url) : []
  const installedItems = scope === 'skill' ? local : equipment ?? []
  const installed = selected && saved ? installedMarketAsset(installedItems, saved.base_url, selected.asset_id) : undefined
  const displayed = detail || selected
  const canPreview = scope === 'expert' || (scope === 'plugin' && selected?.plugin_type === 'agent-plugin')
    || (scope === 'skill' && selected?.plugin_type === 'skill')
  const expertMembers = preview?.kind === 'expert' ? preview.equipment?.members ?? [] : []
  const choices = roles.filter(role => roleFitsTeam(role, expertEngine))
  const mapping = memberRoles.length ? memberRoles : initialRoles(expertMembers, choices.map(role => role.id))
  const mappingReady = mapping.every(id => choices.some(role => role.id === id)) && new Set(mapping).size === mapping.length
  const chooseRole = (index: number, role: string) => {
    const next = [...mapping]
    const previous = next.indexOf(role)
    if (role && previous !== -1) next[previous] = next[index]
    next[index] = role
    setMemberRoles(next)
  }
  const review = async () => {
    if (!selected) return
    const value = await marketApi.preview(selected.asset_id, version)
    if (value.market_url !== saved?.base_url) throw new Error('市场连接已更换，请刷新后重新预览')
    if (value.compatible && value.kind !== scope) throw new Error('市场资产类型已变更，请刷新后重试')
    setPreview({ ...value, expected_version: installed?.version })
    setMemberRoles([])
  }
  const install = async () => {
    if (!preview) return
    const item = await marketApi.install(preview, preview.expected_version, scope === 'expert' ? { engine: expertEngine, roles: mapping } : undefined)
    if (scope === 'skill') {
      void loadEquipment()
    } else {
      setEquipment(current => [item, ...(current ?? []).filter(entry => entry !== installed)])
    }
    setUpdates([])
    setSelected(null)
    setNotice(scope === 'expert' ? '已添加到“我的专家团”，可在创作时选择使用。'
      : scope === 'plugin' ? '插件已保存，可到“我的扩展 → 已安装插件”中启用。'
        : '技能已保存，可到“技能库”中查看并启用。')
  }

  return <section className="store-layout skill-market" aria-labelledby="capability-title">
    <MarketNavigation tab={market.tab} description={market.description} onNavigate={onNavigate} disabled={busy || !!loginId}>
      <button className="store-button" disabled={!config || busy} onClick={() => setSettingsOpen(value => !value)} aria-expanded={settingsOpen}><Settings2 size={15}/>市场连接</button>
    </MarketNavigation>
    <div className="market-content">
    {settingsOpen && config && <div className="market-connection">
      <fieldset disabled={busy || !!loginId} className="pref-fieldset">
        <Field label="市场根地址" hint="可连接官方市场或部署了相同接口的私有市场。"><input value={config.base_url} onChange={e => setConfig({ ...config, base_url: e.target.value, api_key: '' })}/></Field>
        <Field label="登录渠道"><select value={config.oauth_provider} onChange={e => setConfig({ ...config, oauth_provider: e.target.value as MarketConfig['oauth_provider'], api_key: '' })}><option value="gitcode">GitCode</option><option value="github">GitHub</option><option value="agentos">AgentOS</option></select></Field>
        <div className="pref-actions"><button className="btn primary" onClick={() => void act(login)}>网页登录</button><button className="btn" onClick={() => void act(async () => { await saveConnection(); const value = await marketApi.test(); setAccount(value.account); setNotice(value.account ? '市场账户连接成功' : '市场可访问，当前为访客浏览') })}>保存并测试连接</button>
          {config.api_key && <button className="btn" onClick={() => void act(async () => { const value = await marketApi.configure({ ...config, api_key: '' }); setConfig(value); setSaved(value); setAccount(null); setNotice('已清除若境保存的市场登录') })}>退出市场账户</button>}
        </div>
        <details><summary>使用已有用户令牌</summary><Field label="用户访问令牌" hint="使用所选登录渠道认可的用户令牌。保存在本机，不进入源码或安装包。"><Secret value={config.api_key} onChange={api_key => setConfig({ ...config, api_key })}/></Field></details>
      </fieldset>
      {account && <p role="status" className="pref-notice">已连接账户：{account.name || account.login || account.username || String(account.id)}</p>}
      {loginId && <p className="pref-notice" role="status">等待市场登录… {loginUrl && <a href={loginUrl} target="_blank" rel="noreferrer">重新打开登录页</a>} <button className="btn small" onClick={() => void act(async () => { await marketApi.cancelLogin(loginId); setLoginId(''); loginRef.current = ''; setLoginUrl('') })}>取消</button></p>}
    </div>}
    {error && <Failure error={error} retry={() => { if (!saved) void loadConfig(); else setRefresh(n => n + 1) }}/>}
    {equipmentError && <Failure error={equipmentError} retry={() => void loadEquipment()}/>}
    {notice && <p className="pref-notice" role="status">{notice}</p>}
    {scope === 'skill' && <div className="library-filters" role="group" aria-label="市场内容">
      {([['browse', '发现技能'], ['installed', '版本更新'], ['mine', '我的发布']] as const).map(([id, label]) => <button key={id} className={mode === id ? 'active' : ''} aria-pressed={mode === id} disabled={busy} onClick={() => { setMode(id); setPage(1); setError('') }}>{label}</button>)}
    </div>}
    {mode !== 'installed' ? <>
      <form className="market-toolbar" onSubmit={e => { e.preventDefault(); setKeyword(query.trim()); setPage(1); setRefresh(n => n + 1) }}>
        <label className="pref-search"><Search size={16}/><input aria-label="搜索在线市场" placeholder={'搜索' + market.label + '…'} value={query} onChange={e => setQuery(e.target.value)}/></label><button className="btn" disabled={!saved || busy}>搜索</button>
        <select aria-label="市场资产类型" value={kind} onChange={e => { setKind(e.target.value); setPage(1) }}>{market.types.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select>
        <select aria-label="市场排序" value={order} onChange={e => { setOrder(e.target.value); setPage(1) }}><option value="install_count">最多下载</option><option value="update_time">最近更新</option><option value="create_time">最新发布</option></select>
      </form>
      {mode === 'mine' && !saved?.api_key && <p className="pref-hint">查看自己的发布和审核状态，请先在“市场连接”中登录。</p>}
      {loading ? <Loading/> : result && <>
        <p className="pref-hint">共 {result.total} 项</p>
        <div className="store-grid">{result.items.map(asset => {
          const current = saved && installedMarketAsset(installedItems, saved.base_url, asset.asset_id)
          return <article className="store-row market-card" key={asset.asset_id}>
            <span className="market-symbol" aria-hidden="true"><Icon size={21}/></span>
            <div className="market-asset-copy"><h3>{asset.display_name || asset.name || asset.asset_id}</h3>
              {asset.short_desc && <p>{asset.short_desc}</p>}
              <small>{marketTypeLabel(asset.plugin_type)} · {asset.publisher_name || '未知发布者'} · {marketVersion(asset) || '暂无可用版本'} · {asset.install_count ?? 0} 次下载</small>
              {current && <small>{current.marketplace?.version === marketVersion(asset) ? '已安装此版本' : '与已安装版本不同'}</small>}
              {mode === 'mine' && <small>{marketStatus(asset)}</small>}
              <button className="store-button row-action" disabled={busy || !marketVersion(asset)} onClick={() => openAsset(asset)}>查看详情</button>
            </div>
          </article>
        })}</div>
        {!result.items.length && <div className="pref-empty">没有匹配的市场资产</div>}
        {(page > 1 || result.total > result.page_size) && <div className="market-pagination"><button className="btn small" disabled={page <= 1 || busy} onClick={() => setPage(p => p - 1)}>上一页</button><span>第 {page} 页</span><button className="btn small" disabled={page * result.page_size >= result.total || busy} onClick={() => setPage(p => p + 1)}>下一页</button></div>}
      </>}
    </> : <>
      <div className="pref-actions"><p className="pref-hint">从此市场安装了 {local.length} 个技能，可在“技能库”中编辑和启停。</p><button className="btn" disabled={busy || !local.length} onClick={() => void act(async () => { setUpdates(await marketApi.updates()); setNotice('已完成版本检查，可逐项预览并确认更新') })}><RefreshCw size={14}/>检查更新</button></div>
      <div className="skill-grid">{local.map(skill => {
        const update = updates.find(item => item.skill_id === skill.id)
        const source = skill.marketplace!
        const asset = update?.asset ?? { asset_id: source.asset_id, name: skill.name, plugin_type: 'skill', latest_version: source.version, all_versions: [source.version] }
        return <article className="skill-card market-card" key={skill.id}><h3>{skill.name}</h3><p>{skill.description}</p><small>已安装 {source.version} · {skill.enabled ? '已启用' : '未启用'}{source.locally_modified ? ' · 已本地修改' : ''}</small>
          {update?.error ? <p className="pref-error">{update.error}</p> : update && <p className="pref-hint">{update.changed ? '市场当前版本：' + update.available_version : '与市场当前版本一致'}</p>}
          <button className="btn small" disabled={busy} onClick={() => openAsset(asset)}>{update?.changed ? '预览更新' : '查看市场版本'}</button>
        </article>
      })}</div>
      {!local.length && <div className="pref-empty">尚未从此市场安装技能</div>}
    </>}
    {saved && <p className="pref-hint market-address">市场来源<a href={saved.base_url} target="_blank" rel="noreferrer">{saved.base_url}<ExternalLink size={12}/></a></p>}
    </div>
    {selected && <Modal wide title={selected.display_name || selected.name || '市场资产'} onClose={() => { if (!busy) setSelected(null) }}
      footer={<><button className="btn" disabled={busy} onClick={() => setSelected(null)}>关闭</button><span className="grow"/>
        <button className="btn" disabled={busy || !version} onClick={() => void modalAction(async () => { saveMarketBlob(await marketApi.download(selected.asset_id, version), (selected.name || 'skillhub-package') + '-' + version + '.zip') })}><Download size={14}/>下载完整包</button>
        {canPreview && <button className="btn" disabled={busy || !version || (scope !== 'skill' && !equipment)} onClick={() => void modalAction(review)}>预览安装内容</button>}
        {preview?.compatible && <button className="btn primary" disabled={busy || !mappingReady} onClick={() => void modalAction(install)}>{installed ? (scope === 'expert' ? '确认替换专家团' : '确认更新并停用') : (scope === 'expert' ? '导入专家团' : '确认安装')}</button>}
      </>}>
      {modalError && <Failure error={modalError}/>}
      <Field label="市场版本"><select disabled={busy} value={version} onChange={e => { setPreview(null); setVersion(e.target.value) }}>{marketVersions(selected).map(item => <option key={item}>{item}</option>)}</select></Field>
      <p className="pref-hint">{displayed?.publisher_name} · {marketStatus(displayed || selected)} · {displayed?.visibility === 'private' ? '私有资产' : '公开资产'}</p>
      <p className="market-description">{displayed?.detail_desc || displayed?.short_desc || '暂无详细说明'}</p>
      {(displayed?.version_moderation_reject_reason || displayed?.moderation_reject_reason) && <p className="pref-error">{displayed.version_moderation_reject_reason || displayed.moderation_reject_reason}</p>}
      {displayed?.changelog && <p className="market-description">版本说明：{displayed.changelog}</p>}
      <p className="pref-hint">资产 ID：<code>{selected.asset_id}</code></p>
      {scope === 'plugin' && selected.plugin_type === 'system-plugin' && <p className="pref-hint">此版本使用九问的系统插件接口，可下载完整包。</p>}
      {installed && <p className="pref-notice">本地版本 {installed.marketplace?.version}{installed.marketplace?.locally_modified ? '，包含本地修改' : ''}。{scope === 'expert' ? '重新导入会替换本地专家团的分工和绑定。' : '确认更新将替换内容并停用' + market.label + '。'}{scope === 'skill' && '历史版本仍可恢复。'}</p>}
      {preview && <section className="market-preview" aria-label="安装内容预览"><h3>安装内容</h3>
        <p className="pref-hint">来源：{preview.market_url} · {preview.version}</p>
        {preview.reason && <p className="pref-error">{preview.reason}</p>}
        {preview.notes.map(note => <p className="pref-hint" key={note}>{note}</p>)}
        {preview.skill && <><strong>{preview.skill.name}</strong><p>{preview.skill.description}</p><pre>{preview.skill.instructions}</pre></>}
        {preview.equipment && <>
          <strong>{preview.equipment.name}</strong><p>{preview.equipment.description}</p>
          {expertMembers.length > 0 && <>
            <Field label="游戏引擎"><select value={expertEngine} disabled={busy} onChange={e => { setExpertEngine(e.target.value as EngineId); setMemberRoles([]) }}>{engineOptions(engines).map(engine => <option key={engine.id} value={engine.id}>{engine.name}</option>)}</select></Field>
            <p className="pref-hint">为每位专家选择若境角色。工作室会补齐所选引擎的固定成员。</p>
            {expertMembers.map((member, index) => <div className="market-member" key={index}>
              <Field label={member.name}><select disabled={busy} value={mapping[index]} onChange={e => chooseRole(index, e.target.value)}>
                <option value="">选择若境角色</option>{choices.map(role => <option key={role.id} value={role.id}>{role.name}</option>)}
              </select></Field>
              <details><summary>查看角色指令</summary><pre>{member.instructions}</pre></details>
            </div>)}
            {preview.equipment.instructions && <details><summary>专家团协作说明</summary><pre>{preview.equipment.instructions}</pre></details>}
          </>}
          {preview.equipment.skills.length > 0 && <div><h4>随包 Skill</h4>{preview.equipment.skills.map(({ skill, skill_path }) =>
            <details key={skill_path}><summary>{skill.name}</summary><p>{skill.description}</p><pre>{skill.instructions}</pre></details>)}</div>}
        </>}
        <details><summary>完整文件清单 · {preview.files.length} 个文件</summary><ul>{preview.files.map(file => <li key={file}>{file}</li>)}</ul></details>
        <p className="pref-hint market-checksum">SHA-256：{preview.sha256}</p>
      </section>}
      {mode === 'mine' && <div className="pref-actions"><button className="btn danger" disabled={busy || !saved || !version} onClick={async () => {
        if (!saved || !await confirm('确认从市场删除“' + (selected.display_name || selected.name) + '”的 ' + version + ' 版本？此操作会影响市场中的该版本。')) return
        void modalAction(async () => { await marketApi.deleteVersion(saved.base_url, selected.asset_id, version); setSelected(null); setRefresh(n => n + 1); setNotice('市场已确认删除此版本') })
      }}>删除市场中的此版本</button></div>}
    </Modal>}
  </section>
}
