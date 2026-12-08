import { useMemo, useState } from 'react'
import { ArrowUpRight, Layers, LoaderCircle, Sparkles } from 'lucide-react'
import type { CanvasNode } from '../../types'
import { canRender3D } from '../../pixel-effects'
import { resolveCanvasEffect } from '../../composed-effects'
import { effectResultIsCurrent } from '../../canvas-effects'
import PixelEffectCanvas from '../effects/PixelEffectCanvas'
import { useMediaNode } from './useCanvasMedia'
import '../effects/effect-workbench.css'

export default function CanvasEffectNode({ node, overview = false, active = false }: {
  node: Extract<CanvasNode, { type: 'effect' }>; overview?: boolean; active?: boolean
}) {
  const media = useMediaNode(node.id)
  const [hovered, setHovered] = useState(false)
  const effect = useMemo(() => resolveCanvasEffect(node.data), [node.data.effect_id, node.data.composition])
  const unsupported = effect?.kind === '3d' && !canRender3D()
  const open = (mode: 'ai' | 'manual', generate = false) => {
    media?.set(node.id, { workbench: { ...node.data.workbench, mode } }, 'workbench')
    media?.openWorkbench(node.id)
    if (generate) void media?.composeEffect(node.id)
  }
  return <div className="cv-effect-content" onPointerDown={e => e.stopPropagation()} onMouseEnter={() => setHovered(true)} onMouseLeave={() => setHovered(false)}>
    {!overview && <div className="cv-effect-preview">
      {effect && !unsupported ? <PixelEffectCanvas effect={effect} options={node.data.options} active={active || hovered} thumbnail />
        : <p>{unsupported ? '当前环境无法预览 3D 特效，请选择像素或 2D 特效' : '该特效暂不可用，请在工作台重新选择'}</p>}
      <span>{effect?.kind === '3d' ? '3D' : effect?.composition?.style === 'pixel' || !effect?.kind ? '像素' : '2D'} · {node.data.composition ? '我的制作' : '本地渲染'}</span>
    </div>}
    <div className="cv-effect-info"><strong>{effect?.name || node.data.effect_id}</strong><small>{node.data.asset_id
      ? effectResultIsCurrent(node.data) ? '已保存到项目资产' : '参数已修改，需重新保存' : '调整参数后保存精灵图'}</small></div>
    <button className="cv-effect-open" onClick={() => media?.openWorkbench(node.id)}><Sparkles size={14} />打开特效工作台<ArrowUpRight size={14} /></button>
    {!overview && <>
      <label className="cv-field"><span>制作描述</span><textarea rows={2} aria-label="节点特效制作描述" maxLength={2000} value={node.data.prompt ?? ''} placeholder="描述想制作的形状、颜色、动作与节奏" onChange={e => media?.set(node.id, { prompt: e.target.value }, 'prompt')} /></label>
      <div className="cv-effect-create"><button disabled={media?.busy || (node.data.prompt?.trim().length ?? 0) < 2} onClick={() => open('ai', true)}>{media?.busy ? <LoaderCircle size={12} className="spin" /> : <Sparkles size={12} />}AI 制作特效</button><button disabled={media?.busy} onClick={() => open('manual')}><Layers size={12} />手动制作</button></div>
      {node.data.ai_draft && <button className="cv-effect-draft" onClick={() => open('ai')}>新特效草稿已就绪，预览并采用</button>}
      {media?.error && <p className="efw-error" role="alert">{media.error}</p>}
    </>}
    {!overview && <label className="cv-field"><span>使用说明</span><textarea rows={2} aria-label="特效使用说明" maxLength={1500} value={node.data.description}
      placeholder="例如：攻击命中时在敌人身上播放" onChange={e => media?.set(node.id, { description: e.target.value }, 'description')} /></label>}
  </div>
}
