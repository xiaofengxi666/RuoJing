import { ArrowDownToLine, Blocks, CircleHelp, FolderOpen, Moon, Puzzle, Settings, Sparkles, Users2, WandSparkles, Workflow } from 'lucide-react'
import type { View } from '../App'

type Props = {
  view: View
  onHome: () => void
  onProjects: () => void
  onSettings: () => void
  onUpdates: () => void
  onGuide: () => void
  onCommunity: () => void
  onCanvas: () => void
  onComponents: () => void
  onExtensions: () => void
  onEffects: () => void
  ecosystemActive: boolean
  onEcosystem: () => void
}

export default function Rail({ view, onHome, onProjects, onSettings, onUpdates, onGuide, onCommunity, onCanvas, onComponents, onExtensions, onEffects, ecosystemActive, onEcosystem }: Props) {
  const item = (active: boolean, label: string) => ({
    className: 'rail-item' + (active ? ' active' : ''),
    'aria-label': label,
    title: label,
    'aria-current': active ? ('page' as const) : undefined,
  })

  return (
    <nav className="rail" aria-label="主导航">
      <button className="rail-logo" aria-label="若境首页" title="返回创作首页" onClick={onHome}>
        <img src="/logo.png" alt="" />
      </button>
      <button {...item(view.kind === 'home', '创作首页')} onClick={onHome}>
        <Sparkles size={19} />
        <span>创作</span>
      </button>
      <button {...item(view.kind === 'projects' || view.kind === 'project', '我的项目')} onClick={onProjects}>
        <FolderOpen size={19} />
        <span>项目</span>
      </button>
      <button {...item(view.kind === 'canvas', '创作画布')} onClick={onCanvas} title="创作画布：图片、文本、视频、3D 与游戏规则节点">
        <Workflow size={19} /><span>画布</span>
      </button>
      <button {...item(view.kind === 'components', '游戏组件')} onClick={onComponents}><Blocks size={19}/><span>组件</span></button>
      <button {...item(view.kind === 'effects', '游戏特效')} onClick={onEffects}><WandSparkles size={19}/><span>特效</span></button>
      <button {...item(ecosystemActive, '生态')} onClick={onEcosystem}><Moon size={19}/><span>生态</span></button>
      <button {...item(view.kind === 'extensions', '扩展中心')} onClick={onExtensions}><Puzzle size={19}/><span>扩展</span></button>
      <button {...item(view.kind === 'community', '创作者社区')} onClick={onCommunity}>
        <Users2 size={19} /><span>社区</span>
      </button>
      <div className="rail-utilities">
        <button {...item(view.kind === 'settings', '设置')} onClick={onSettings}>
          <Settings size={19} />
          <span>设置</span>
        </button>
        <button {...item(view.kind === 'guide', '使用指南')} onClick={onGuide}>
          <CircleHelp size={19} />
          <span>指南</span>
        </button>
        <button {...item(view.kind === 'updates', '应用更新')} onClick={onUpdates}>
          <ArrowDownToLine size={19} />
          <span>更新</span>
        </button>
      </div>
    </nav>
  )
}
