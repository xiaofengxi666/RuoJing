import { useEffect, useRef, useState } from 'react'
import { Redo2, Save, Undo2 } from 'lucide-react'
import { adjustmentHistory } from '../../model-viewer-state'
import type { ProportionAdjustment } from '../../model-viewer-state'
import type { ModelInfo } from './ModelViewer'

export type ProportionDraft = { adjustment: ProportionAdjustment; overlay: {
  enabled: boolean; opacity: number; height_m: number; floor: number; horizontal: Record<'front' | 'right' | 'back', number>
} }
type Props = { height: number; tool: 'web' | 'blender'; info: ModelInfo | null; view: string; disabled: boolean; busy: boolean
  changed: (value: ProportionDraft) => void; save: (value: ProportionAdjustment) => void }

export default function CharacterProportions({ height, tool, info, view, disabled, busy, changed, save }: Props) {
  const [history, setHistory] = useState(() => ({ values: [{ adjustment: { part_names: [], scale: 1, offset: [0, 0, 0], height_m: height },
    overlay: { enabled: true, opacity: .35, height_m: height, floor: 0, horizontal: { front: 0, right: 0, back: 0 } } } as ProportionDraft], index: 0 }))
  const draft = history.values[history.index]
  const callback = useRef(changed); callback.current = changed
  useEffect(() => { callback.current(draft) }, [draft])
  const commit = (value: ProportionDraft) => setHistory(previous => adjustmentHistory(previous, value))
  const adjust = (value: Partial<ProportionAdjustment>) => commit({ ...draft, adjustment: { ...draft.adjustment, ...value } })
  const overlay = (value: Partial<ProportionDraft['overlay']>) => commit({ ...draft, overlay: { ...draft.overlay, ...value } })
  const side = view === 'right' || view === 'back' ? view : 'front'
  const animated = !!info?.bones || (tool === 'web' && !!info?.sourceAnimations?.length)
  const flat = info && !(info.dimensions_m[1] > 0)
  return <section className="cw-proportions"><h3>比例与参考图</h3><p className="cw-muted">{animated ? '请选择绑骨和添加动作前的静态模型。' : flat ? '模型没有可测量的垂直高度，请核对 Y 向上。' : tool === 'web' ? '保存到新的 GLB，保留原模型、网格和贴图。' : '保存后由 Blender 生成新的模型和工程。'}</p>
    <div className="cw-button-row"><button aria-label="撤销比例调整" disabled={busy || history.index === 0} onClick={() => setHistory(h => ({ ...h, index: h.index - 1 }))}><Undo2 size={14} />撤销</button><button aria-label="重做比例调整" disabled={busy || history.index === history.values.length - 1} onClick={() => setHistory(h => ({ ...h, index: h.index + 1 }))}><Redo2 size={14} />重做</button></div>
    <fieldset disabled={busy || disabled || animated || !!flat}>
      <label>目标总高度（米）<input aria-label="比例目标高度" type="number" min={.2} max={5} step={.01} value={draft.adjustment.height_m} onChange={e => { const value = e.target.valueAsNumber; if (Number.isFinite(value) && value >= .2 && value <= 5) commit({ adjustment: { ...draft.adjustment, height_m: value }, overlay: { ...draft.overlay, height_m: value } }) }} /></label>
      <label>要调整的部件<select aria-label="比例编辑部件" multiple size={Math.min(5, Math.max(2, info?.parts.length ?? 2))} value={draft.adjustment.part_names} onChange={e => adjust({ part_names: [...e.target.selectedOptions].map(option => option.value) })}>{info?.parts.map(name => <option key={name} value={name}>{info.partLabels?.[name] ?? name}</option>)}</select><small>按 Ctrl / ⌘ 可多选头发与头部；不选部件时只调整总高度。</small></label>
      <button className="cw-text-button" disabled={!draft.adjustment.part_names.length} onClick={() => adjust({ part_names: [], scale: 1, offset: [0, 0, 0] })}>清除部件选择</button>
      <label>部件大小 · {Math.round(draft.adjustment.scale * 100)}%<input aria-label="部件比例" type="range" min={.2} max={3} step={.01} value={draft.adjustment.scale} disabled={!draft.adjustment.part_names.length} onChange={e => adjust({ scale: Number(e.target.value) })} /></label>
      {['左右', '上下', '前后'].map((label, axis) => <label key={axis}>{label}偏移 · {draft.adjustment.offset[axis].toFixed(3)} m<input aria-label={`部件${label}偏移`} type="range" min={-1} max={1} step={.005} value={draft.adjustment.offset[axis]} disabled={!draft.adjustment.part_names.length} onChange={e => { const offset = [...draft.adjustment.offset] as [number, number, number]; offset[axis] = Number(e.target.value); adjust({ offset }) }} /></label>)}
      <button className="cw-primary" disabled={!info} onClick={() => save(draft.adjustment)}><Save size={15} />保存比例到新产物</button>
    </fieldset>
    {disabled && <p className="cw-muted">请在当前比例阶段编辑；历史或已确认阶段可先建立新版本。</p>}
    <fieldset disabled={busy}><legend>三视图叠加</legend>
      <label className="cw-toggle"><input type="checkbox" checked={draft.overlay.enabled} onChange={e => overlay({ enabled: e.target.checked })} />显示参考图</label>
      <p className="cw-muted">正面、右侧和背面共用参考高度与脚底，水平位置可分别调整。</p>
      <label>透明度<input aria-label="参考图透明度" type="range" min={0} max={1} step={.05} value={draft.overlay.opacity} onChange={e => overlay({ opacity: Number(e.target.value) })} /></label>
      <label>参考高度 · {draft.overlay.height_m.toFixed(2)} m<input aria-label="参考图高度" type="range" min={.2} max={5} step={.01} value={draft.overlay.height_m} onChange={e => overlay({ height_m: Number(e.target.value) })} /></label>
      <label>脚底位置 · {draft.overlay.floor.toFixed(2)} m<input aria-label="参考图脚底" type="range" min={-1} max={1} step={.01} value={draft.overlay.floor} onChange={e => overlay({ floor: Number(e.target.value) })} /></label>
      <label>当前视图水平位置<input aria-label="参考图水平位置" type="range" min={-2} max={2} step={.01} value={draft.overlay.horizontal[side]} onChange={e => overlay({ horizontal: { ...draft.overlay.horizontal, [side]: Number(e.target.value) } })} /></label>
    </fieldset>
  </section>
}
