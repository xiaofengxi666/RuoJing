import { useCallback, useEffect, useState } from 'react'
import { ArrowUpRight, Check, ChevronDown, Copy, Pencil, Plus, Search, Users } from 'lucide-react'
import { api, errMsg } from '../../api'
import { useMeta } from '../../meta'
import { polishTemplates } from '../../polish-teams'
import type { CapabilityCatalogItem, TeamFields, TeamProfile } from '../../types'
import { engineIcon, engineShort } from '../../ui'
import { CapabilityBadges } from './CapabilityBindings'
import type { ExpertSection } from '../../workspace-routes'
import TeamEditorDialog, { blankTeam as blank } from '../team/TeamEditorDialog'
import { Failure, Loading } from '../settings/controls'

const templates: (TeamFields & { tag: string })[] = [
  { ...blank(), skill_presets: ['progression', 'interface'], tag: '系统与数值', name: '资源经营小组', description: '推演保守路线和投资路线，验证玩家何时能做出第一次取舍。', members: ['producer', 'systems_designer', 'ux_designer', 'web_engineer', 'playtester', 'qa'].map(role => ({ role, instructions: '' })), instructions: '数值策划对照两条可玩的资源账本，交互设计师据此定义价格、确认和余额不足反馈；工程接入后从相同初始库存试玩两条路线。' },
  { ...blank(), skill_presets: ['rpg-narrative', 'level-generation'], tag: '探索叙事', name: '分支关卡小组', description: '在同一张地图上安排地标、选择、错路恢复和合流后的回响。', members: ['producer', 'level_designer', 'narrative_designer', 'web_engineer', 'playtester', 'qa'].map(role => ({ role, instructions: '' })), instructions: '先对齐共用场景与选择点。关卡设计师交尺度和路线，叙事设计师交选择条件和可见后果，各自维护独立文件。工程接入后分别从选择前走到合流处，复核错路也能返回。' },
  { ...blank(), skill_presets: ['studio-prototype'], tag: '轻量原型', name: '网页游戏小队', description: '从玩法、音效制作到实际试玩与可玩原型。', members: ['producer', 'designer', 'sound_designer', 'web_engineer', 'playtester', 'qa'].map(role => ({ role, instructions: '' })), instructions: '先明确核心循环，由音效师制作音频模块、工程师接入玩法反馈与静音控制。完成后由体验官实际试玩桌面与手机版本，修复问题后再交 QA 验收。' },
  { ...blank('godot'), skill_presets: ['godot-core', 'godot-2d'], tag: '2D 制作', name: '像素冒险工作室', description: '为 Godot 2D 游戏组合策划、美术、音效、程序与验收。', members: ['producer', 'designer', 'artist', 'sound_designer', 'godot_engineer', 'qa'].map(role => ({ role, instructions: '' })), instructions: '统一像素网格与视觉风格。音效师负责声音反馈和混音约定，工程师接入玩法。先完成角色移动和关卡循环，再补齐美术、音效与异常场景。' },
  { ...blank('godot'), skill_presets: ['godot-3d', 'art-assets'], tag: '3D 探索', name: '三维世界创作组', description: '让关卡设计、建模、音效和工程实现顺畅衔接。', members: ['producer', 'designer', 'modeler', 'sound_designer', 'godot_engineer', 'qa'].map(role => ({ role, instructions: '' })), instructions: '先用灰盒验证比例、角色控制和镜头，再替换模型资产。音效师制作环境与交互声音，工程师接入。每次导入后检查比例、碰撞、音频生命周期与运行表现。' },
  { ...blank(), skill_presets: ['action-combat', 'controls'], tag: '动作手感', name: '动作打击工坊', description: '为横版动作与平台跳跃打磨手感、特效与打击反馈。', members: ['producer', 'designer', 'artist', 'motion_designer', 'vfx_engineer', 'sound_designer', 'web_engineer', 'playtester', 'qa'].map(role => ({ role, instructions: '' })), instructions: '策划在 GDD 写清界面与交互规格和动作清单。动作设计师交付手感参数与帧数据，特效工程师和音效师按命中时机制作反馈，工程师统一接入。体验官对照规格检查手机热区、安全区与首屏引导，手感留给人工确认。' },
  { ...blank(), skill_presets: ['studio-iteration', 'performance'], tag: '系统架构', name: '系统架构工坊', description: '先设计开发架构、模块接口与 Mermaid 架构图，再协同实现复杂系统。', members: ['producer', 'designer', 'architect', 'sound_designer', 'web_engineer', 'playtester', 'qa'].map(role => ({ role, instructions: '' })), instructions: '策划先完成 GDD，架构设计师据此编写 ARCHITECTURE.md，绘制模块依赖图与状态流转图，明确文件职责边界与跨角色接口契约。音效师与工程师按架构约定并行开发，最后经体验官实际试玩与 QA 验收。' },
  { ...blank(), skill_presets: ['anime-game'], tag: '二次元美术', name: '二游视觉工坊', description: '确立二次元风格基调、箱庭模块化场景与高识别度角色资产的协同制作。', members: [
    { role: 'producer', instructions: '按「基调与架构 → 资产与白盒 → 接入与实机分离度验收」推进分工。' },
    { role: 'designer', instructions: '先在 GDD 锁定单一主导美术基调（奇幻自然/科幻混搭/萌系潮玩/东方废土水墨）与场景架构（默认箱庭模块化复用）。' },
    { role: 'level_designer', instructions: '按箱庭模块化或连续大空间规划地标与复用组件清单，统一网格尺度与单关光影基调。' },
    { role: 'artist', instructions: '遵守高度简化、夸张变形、简洁饱和色、清晰线条与高识别度剪影原则；全批资产共用同一英文 style 基座，3D 角色先出纯色底正面全身 A-pose 参考图。' },
    { role: 'modeler', instructions: '优先保证四视图剪影辨识度与规整布线，细节靠贴图与轮廓表达而非盲目堆面；参考 hero-delivery.json 写入 MODEL_DELIVERY.json 并核对尺寸、原点与面数预算。' },
    { role: 'vfx_engineer', instructions: '特效服从既定视觉基调（元素流光/霓虹粒子/波普动效/水墨烟尘），不遮挡角色轮廓与玩法预警。' },
    { role: 'web_engineer', instructions: '接入卡通着色、描边与角色动画时保持角色与背景明度分离，确保受击闪白与玩法预警不被吞掉。' },
    { role: 'playtester', instructions: '在实际镜头下核验角色静止、移动与背光时的剪影清晰度、脚底漂移与武器穿模。' },
    { role: 'qa', instructions: '核对 MODEL_DELIVERY.json 实测与运行引用证据，确认镜头分离度与回归用例通过后再签收。' },
  ], instructions: '先定美术基调与场景复用方案，再锁角色剪影与色板；所有资产接入后由体验官在实际镜头下核验角色与背景分离度，再交 QA 验收。' },
  { ...blank(), skill_presets: ['wechat-mini-game', 'douyin-mini-game', 'kuaishou-mini-game'], tag: '小游戏多端', name: '小游戏多端工坊', description: '面向微信、抖音、快手小游戏的竖屏首局原型、薄平台适配层与商业化/提审准备。', members: [
    { role: 'producer', instructions: '只参考目标平台对应的方法，明确首局验收标准与提审清单。' },
    { role: 'designer', instructions: '聚焦短视频/小游戏前 10 秒可理解的核心循环、结算与重开闭环，避免首屏阻塞引导。' },
    { role: 'ux_designer', instructions: '按竖屏安全区与右上角宿主胶囊位置设计 HUD 与触控热区，保证取消与弱网回退路径清晰。' },
    { role: 'web_engineer', instructions: '用薄平台适配层隔离 wx.*/tt.*/ks.* 渲染、触控、音频、存储、广告与分享接口，保持核心规则与存档可复用。' },
    { role: 'playtester', instructions: '按手机视口实测首局操作、结算、重开与失焦恢复，记录误触和遮挡问题。' },
    { role: 'qa', instructions: '核对首局回归、前后台暂停与平台回调边界，不把模拟器结果等同于真机通过。' },
  ], instructions: '先确认目标平台，再选用对应方法。保持核心玩法与平台适配解耦，先跑通首局再接入广告、录屏分享与复访入口。' },
  { ...blank(), skill_presets: ['tower-defense'], tag: '塔防策略', name: '塔防策略工坊', description: '设计塔防路线、波次预告、炮台经济取舍与前两波试玩平衡。', members: [
    { role: 'producer', instructions: '优先交付可对比建新塔与升级旧塔的前两波闭环。' },
    { role: 'designer', instructions: '明确塔种职责分化、敌军抗性/速度特征与波次预告节奏。' },
    { role: 'systems_designer', instructions: '输出 BALANCE.md 推演初始资金、造价、升级回本与漏怪惩罚。' },
    { role: 'level_designer', instructions: '规划拐角射程覆盖、出怪口预告与基地防线尺度。' },
    { role: 'ux_designer', instructions: '确保射程预览、建造/升级确认与取消不遮挡战场。' },
    { role: 'web_engineer', instructions: '实现索敌、弹道、波次调度与可复现的批量试玩接口。' },
    { role: 'playtester', instructions: '复走保守建塔与集中升级两条路线，核对前两波节奏与触屏命中。' },
    { role: 'qa', instructions: '核对波次结算、基地生命归零、重开清理与数值一致性。' },
  ], instructions: '围绕路线视野、波次预告与建塔/升级代价建立可验证的前两波循环。' },
  { ...blank(), skill_presets: ['card-roguelike'], tag: '卡牌肉鸽', name: '卡牌肉鸽工坊', description: '搭建卡组构筑、抽牌洗牌、费用结算与地牢/局外成长循环。', members: [
    { role: 'producer', instructions: '锁定一局 3 场战斗的最小构筑闭环。' },
    { role: 'designer', instructions: '定义 2–3 套核心流派协同、牌库/手牌/弃牌区流转与敌方意图预告。' },
    { role: 'systems_designer', instructions: '推演费用曲线、抽牌效率、伤害/护甲数值与掉落权重。' },
    { role: 'ux_designer', instructions: '保证手牌扇形布局、拖拽/点选出牌取消、词条悬浮说明与弃牌堆查看清晰无误触。' },
    { role: 'artist', instructions: '统一卡面框体、费用徽章与意图图标的明度层级和可读性。' },
    { role: 'web_engineer', instructions: '用数据驱动卡牌效果结算队列与可复现随机种子，避免连点重复出牌。' },
    { role: 'playtester', instructions: '实测出牌、撤销、回合切换、洗牌与奖励三选一流程。' },
    { role: 'qa', instructions: '验证费用扣减、状态层数结算、牌库空抽洗牌与重开状态归零。' },
  ], instructions: '优先做实清晰的手牌交互、可追踪的效果结算与两条不同流派的试玩对照。' },
  { ...blank(), skill_presets: ['rpg-narrative', 'progression'], tag: 'RPG 叙事', name: 'RPG 叙事工坊', description: '融合角色养成、探索关卡、分支对话与存读档的 RPG 制作小组。', members: [
    { role: 'producer', instructions: '先交付包含探索、对话选择与一场战斗的垂直切片。' },
    { role: 'designer', instructions: '统筹核心玩法循环、任务推进节点与背包/装备入口。' },
    { role: 'systems_designer', instructions: '设计属性公式、升级成长、装备词条与战斗数值边界。' },
    { role: 'level_designer', instructions: '安排探索地标、交互点与可折返支线路径。' },
    { role: 'narrative_designer', instructions: '维护 NARRATIVE.md 条件表，写明分支触发条件、一次性状态与合流回响。' },
    { role: 'ux_designer', instructions: '统一对话选项焦点导航、背包/任务菜单切换与存读档提示。' },
    { role: 'sound_designer', instructions: '设计探索与战斗音乐状态切换、对话打字音与升级反馈音效。' },
    { role: 'web_engineer', instructions: '实现数据驱动对话运行器、状态旗标与版本化存档迁移。' },
    { role: 'playtester', instructions: '实测两条关键分支选择、装备穿戴与存读档恢复一致性。' },
    { role: 'qa', instructions: '核对任务状态机、存档损坏兜底、对话重复触发与数值边界。' },
  ], instructions: '以数据驱动的对话与任务状态表为准，确保选择后果在场景与存档中可复现。' },
  { ...blank('dsl'), skill_presets: ['puzzle'], tag: 'DSL 规则解谜', name: 'DSL 规则解谜工坊', description: '面向若境 DSL 引擎的规则解谜、线索反推与可复现试玩验证小组。', members: [
    { role: 'producer', instructions: '聚焦 3–5 关层层递进的规则顿悟。' },
    { role: 'designer', instructions: '从希望玩家领悟的一条核心规则反推教学关、变体关与合理错解反馈。' },
    { role: 'level_designer', instructions: '给出每关布局、预期解法步骤、撤销/重置验证与无死局检查。' },
    { role: 'ux_designer', instructions: '保证网格高亮、撤销/重开按钮与非颜色状态提示在桌面和手机端都清晰。' },
    { role: 'dsl_engineer', instructions: '在 DSL 工程中实现确定性规则结算、撤销栈与可复现关卡数据。' },
    { role: 'playtester', instructions: '复走每关预期解法与典型错解，确认失败提示能引导玩家自行修正。' },
    { role: 'qa', instructions: '核对撤销恢复、连续快速输入防穿透、通关结算与全关重开。' },
  ], instructions: '确保每关解法可验证、撤销无残留，并通过 DSL 规则检查与试玩回归。' },
  { ...blank('unity'), skill_presets: ['studio-production', 'performance'], tag: '跨平台引擎', name: '跨平台引擎工坊', description: '面向 Unity、Unreal、Cocos、AOT 与移动端的跨平台引擎开发与架构协作团队。', members: [
    { role: 'producer', instructions: '先核对目标引擎版本、导出目标与本地工具链状态，区分工程内可验与目标设备待验项。' },
    { role: 'designer', instructions: '结合目标平台输入方式（键鼠/手柄/触屏）与包体/性能边界定首局范围。' },
    { role: 'architect', instructions: '编写 ARCHITECTURE.md 明确场景组织、资源加载、平台适配层与核心状态边界。' },
    { role: 'artist', instructions: '按目标平台分辨率与渲染管线约束交付统一风格的贴图、图标与 UI 素材。' },
    { role: 'modeler', instructions: '按目标平台面数与材质预算交付 GLB/FBX 模型，并用 MODEL_DELIVERY.json 实测尺寸与原点。' },
    { role: 'sound_designer', instructions: '按平台音频解码与前后台打断规则制作 BGM 循环与事件音效表。' },
    { role: 'engine_engineer', instructions: '遵循当前引擎脚手架与构建规范实现核心玩法与导出配置，交接实测结果与待验入口。' },
    { role: 'qa', instructions: '执行 engine_validate、构建检查与边界回归，如实区分工具实测与真机待验项。' },
  ], instructions: '按当前项目的引擎和目标设备组织分工，区分可复现的本地构建结果与待确认的设备表现。' },
  ...Object.values(polishTemplates),
]

type Editor = { form: TeamFields; item?: TeamProfile }

type Props = {
  section: ExpertSection
  query: string
  onClearSearch: () => void
  onUse: (team: TeamProfile) => void
  onSkills: (role: string) => void
}

export default function ExpertLibrary({ section, query, onClearSearch, onUse, onSkills }: Props) {
  const { roles } = useMeta()
  const [teams, setTeams] = useState<TeamProfile[] | null>(null)
  const [capCatalog, setCapCatalog] = useState<CapabilityCatalogItem[] | null>(null)
  const [templateTag, setTemplateTag] = useState('全部')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [editor, setEditor] = useState<Editor | null>(() => section === 'create' ? { form: blank() } : null)
  const load = useCallback(() => {
    setError('')
    api.teams().then(setTeams).catch(e => setError(errMsg(e)))
    api.capabilityStatus().then(data => { if (data.summary) setCapCatalog(data.summary) }).catch(() => { /* Optional live status. */ })
  }, [])
  useEffect(load, [load])
  const open = (form: TeamFields, item?: TeamProfile) => { setError(''); setEditor({ form, item }) }
  const needle = query.trim().toLowerCase()
  const visible = teams?.filter(item => `${item.name} ${item.description}`.toLowerCase().includes(needle))
  const visibleRoles = roles.filter(role => [role.id, role.name, role.description, role.engines?.map(engineShort).join(' ')].join(' ').toLowerCase().includes(needle))
  const templateTags = ['全部', ...Array.from(new Set(templates.map(template => template.tag)))]
  const visibleTemplates = templates.filter(template => (templateTag === '全部' || template.tag === templateTag) &&
    `${template.name} ${template.description} ${template.tag} ${engineShort(template.engine)}`.toLowerCase().includes(needle))

  return <div className="capability-content">
    {section === 'square' ? <>
      <div className="store-filters" role="group" aria-label="按模板分类筛选">{templateTags.map(tag => <button key={tag} aria-pressed={templateTag === tag} onClick={() => setTemplateTag(tag)}>{tag}</button>)}</div>
      {visibleTemplates.length ? <section className="store-group">
        <h2>{visibleTemplates.length} 个团队模板</h2>
        <div className="store-grid team-template-grid">{visibleTemplates.map(template => {
          const Icon = engineIcon(template.engine)
          return <article className="store-row team-template-row" key={template.name}>
            <span className="expert-role-symbol" aria-hidden="true"><Icon size={21}/></span>
            <div className="expert-role-copy"><h3>{template.name}</h3><p>{template.description}</p>
              <details className="team-template-members">
                <summary>{engineShort(template.engine)} · {template.tag} · {template.members.length} 位成员 · {template.skill_presets?.length} 组技能<ChevronDown size={12}/></summary>
                <div className="skill-roles">{template.members.map(member => <span key={member.role}>{roles.find(role => role.id === member.role)?.name ?? member.role}</span>)}</div>
              </details>
              <button className="store-button row-action" aria-label={`使用${template.name}创建专家团`} onClick={() => open(template)}><Copy size={14}/>以此创建</button>
            </div>
          </article>
        })}</div>
      </section> : <div className="store-no-results"><Search size={24}/><strong>没有匹配的团队模板</strong><button onClick={() => { onClearSearch(); setTemplateTag('全部') }}>清除筛选</button></div>}
    </> : section === 'roles' ? <>
      {!roles.length ? <p className="pref-hint">正在读取专家角色，请确认核心服务已连接。</p> : visibleRoles.length ? <div className="store-grid expert-role-grid">{visibleRoles.map(role => <article className="store-row" key={role.id}>
        <span className="expert-role-symbol" style={{ color: role.color }}><Users size={21}/></span>
        <div className="expert-role-copy"><h3>{role.name}</h3><p>{role.description}</p><small>{role.engines?.length ? role.engines.map(engineShort).join(' · ') : '适用所有引擎'}</small>
          <button className="store-button row-action" aria-label={`查看${role.name}的适用技能`} onClick={() => onSkills(role.id)}>查看适用技能<ArrowUpRight size={14}/></button>
        </div>
      </article>)}</div> : <div className="store-no-results"><Search size={24}/><strong>没有匹配的专家角色</strong><button onClick={onClearSearch}>清除搜索</button></div>}
    </> : <>
      <div className="library-toolbar"><span className="pref-hint" role="status">{visible && `${visible.length} 个专家团`}</span><button className="store-button solid" onClick={() => open(blank())}><Plus size={15}/>新建专家团</button></div>
      {!teams && !error && <Loading/>}
      <div className="capability-grid">{visible?.map(item => <article className="capability-card" key={item.id}><div className="capability-card-meta"><span className="pref-tag">{engineShort(item.engine)}</span><small>{item.enabled ? '已启用' : '已停用'}</small></div><h3>{item.name}</h3><p>{item.description}</p><div className="skill-roles">{item.members.map(member => <span key={member.role}>{roles.find(role => role.id === member.role)?.name ?? member.role}</span>)}</div>{!!item.capabilities?.length && <CapabilityBadges capabilities={item.capabilities} catalog={capCatalog}/>}<div className="capability-card-actions"><button className="store-button" onClick={() => open(item, item)}><Pencil size={14}/>编辑</button><button className="store-button" aria-label={`复制 ${item.name}`} onClick={() => open({ ...item, name: `${item.name.slice(0, 72)} · 副本` })}><Copy size={14}/></button><button className="store-button solid primary" disabled={!item.enabled} onClick={() => onUse(item)}>使用<ArrowUpRight size={14}/></button></div></article>)}</div>
      {teams && !visible?.length && <div className="pref-empty"><Users size={32}/><strong>{needle ? '没有匹配的专家团' : '还没有专家团'}</strong>{needle ? <button className="store-button" onClick={onClearSearch}>清除搜索</button> : <p>新建专家团，或从“团队模板”中选择一套分工。</p>}</div>}
    </>}
    {notice && <p className="pref-success" role="status"><Check size={15}/>{notice}</p>}
    {error && !editor && <Failure error={error} retry={load}/>}
    {editor && <TeamEditorDialog initial={editor.form} item={editor.item} onClose={() => setEditor(null)} onSaved={saved => {
      setTeams(items => [saved, ...(items ?? []).filter(item => item.id !== saved.id)])
      setEditor(null); setNotice('专家团已保存，可从首页或项目中选择使用。')
    }} onDeleted={item => {
      setTeams(items => items?.filter(entry => entry.id !== item.id) ?? [])
      setEditor(null)
    }}/>}
  </div>
}
