import { FolderOpen, Moon, Settings, Sparkles, Users2, WandSparkles, Workflow } from 'lucide-react'
import type { View } from '../../workspace-routes'

type Props = {
  view: View
  onHome: () => void
  onProjects: () => void
  onSettings: () => void
  onCommunity: () => void
  onCanvas: () => void
  onEffects: () => void
  ecosystemActive: boolean
  onEcosystem: () => void
}

export default function Rail({ view, onHome, onProjects, onSettings, onCommunity, onCanvas, onEffects, ecosystemActive, onEcosystem }: Props) {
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
      <button {...item(view.kind === 'canvas' || view.kind === 'components', '创作画布')} onClick={onCanvas} title="创作画布：图片、文本、视频、3D 与游戏规则节点">
        <Workflow size={19} /><span>画布</span>
      </button>
      <button {...item(view.kind === 'effects', '游戏特效')} onClick={onEffects}><WandSparkles size={19}/><span>特效</span></button>
      <button {...item(ecosystemActive, '生态与扩展')} onClick={onEcosystem}><Moon size={19}/><span>生态与扩展</span></button>
      <button {...item(view.kind === 'community', '创作者社区')} onClick={onCommunity}>
        <Users2 size={19} /><span>社区</span>
      </button>
      <div className="rail-utilities">
        <button {...item(view.kind === 'settings' || view.kind === 'updates', '设置')} onClick={onSettings}>
          <Settings size={19} />
          <span>设置</span>
        </button>
      </div>
    </nav>
  )
}
