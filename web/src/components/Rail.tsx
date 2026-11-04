import { ArrowDownToLine, Blocks, CircleHelp, FolderOpen, Puzzle, Settings, Sparkles, Users, Users2, Workflow } from 'lucide-react'
import type { View } from '../App'
import type { CapabilityKind } from './CapabilityPage'

type Props = {
  view: View
  onHome: () => void
  onProjects: () => void
  onSettings: () => void
  onUpdates: () => void
  onGuide: () => void
  onCommunity: () => void
  onCanvas: () => void
  onCapability: (kind: CapabilityKind) => void
}

export default function Rail({ view, onHome, onProjects, onSettings, onUpdates, onGuide, onCommunity, onCanvas, onCapability }: Props) {
  const item = (active: boolean) => ({
    className: 'rail-item' + (active ? ' active' : ''),
    'aria-current': active ? ('page' as const) : undefined,
  })

  return (
    <nav className="rail" aria-label="主导航">
      <button className="rail-logo" aria-label="若境首页" title="返回创作首页" onClick={onHome}>
        <img src="/logo.png" alt="" />
      </button>
      <button {...item(view.kind === 'home')} onClick={onHome}>
        <Sparkles size={19} />
        <span>创作</span>
      </button>
      <button {...item(view.kind === 'projects' || view.kind === 'project')} onClick={onProjects}>
        <FolderOpen size={19} />
        <span>项目</span>
      </button>
      <button {...item(view.kind === 'canvas')} onClick={onCanvas} title="创作画布：图片、文本、视频、3D 与游戏规则节点">
        <Workflow size={19} /><span>画布</span>
      </button>
      <button {...item(view.kind === 'experts')} onClick={() => onCapability('experts')}><Users size={19}/><span>专家</span></button>
      <button {...item(view.kind === 'skills')} onClick={() => onCapability('skills')}><Blocks size={19}/><span>技能</span></button>
      <button {...item(view.kind === 'extensions')} onClick={() => onCapability('extensions')}><Puzzle size={19}/><span>扩展</span></button>
      <button {...item(view.kind === 'community')} onClick={onCommunity}>
        <Users2 size={19} /><span>社区</span>
      </button>
      <div className="rail-utilities">
        <button {...item(view.kind === 'settings')} onClick={onSettings}>
          <Settings size={19} />
          <span>设置</span>
        </button>
        <button {...item(view.kind === 'guide')} onClick={onGuide}>
          <CircleHelp size={19} />
          <span>指南</span>
        </button>
        <button {...item(view.kind === 'updates')} onClick={onUpdates}>
          <ArrowDownToLine size={19} />
          <span>更新</span>
        </button>
      </div>
    </nav>
  )
}
