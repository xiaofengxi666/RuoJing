import { useState } from 'react'
import { Combine } from 'lucide-react'
import { assemblySettings } from '../../character-workflow'
import type { Vec3 } from '../../model-viewer-state'

export default function CharacterAssembly({ busy, saved, save }: { busy: boolean; saved?: unknown; save: (fraction: number, offset: Vec3) => void }) {
  const [settings, setSettings] = useState(() => assemblySettings(saved))
  const { fraction, offset } = settings
  return <section className="cw-proportions"><fieldset disabled={busy}><legend>头身拼装</legend>
    <label>头部占总高度 · {Math.round(fraction * 100)}%<input type="range" aria-label="头部占总高度" min={.08} max={.55} step={.01} value={fraction} onChange={event => setSettings({ ...settings, fraction: Number(event.target.value) })} /></label>
    {['左右', '上下', '前后'].map((direction, axis) => <label key={direction}>头部{direction}偏移 · {offset[axis].toFixed(3)} m<input type="range" aria-label={`头部${direction}偏移`} min={-2} max={2} step={.005} value={offset[axis]} onChange={event => {
      const next: Vec3 = [...offset]; next[axis] = Number(event.target.value); setSettings({ ...settings, offset: next })
    }} /></label>)}
    <p className="cw-muted">头部和身体保留独立分组，头颈接缝不会自动焊接。</p>
    <button className="cw-primary" onClick={() => save(fraction, offset)}><Combine size={15} />生成头身拼装模型</button>
  </fieldset></section>
}
