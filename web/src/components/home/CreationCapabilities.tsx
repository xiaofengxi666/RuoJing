import { Bot, Sparkles, User, Users } from 'lucide-react'
import type { GenerationOptions, ProductionRoute, Role, RunMode } from '../../types'
import CreationSelect from './CreationSelect'
import './creation-capabilities.css'

export function CreationModeSelect({ value, onChange, disabled }: {
  value: RunMode; onChange: (mode: RunMode) => void; disabled?: boolean
}) {
  return <CreationSelect<RunMode> label="创作模式" icon={value === 'agent' ? Bot : Users} value={value}
    onChange={onChange} disabled={disabled} options={[
      { value: 'agent', label: '单智能体', description: '一个智能体完成制作与自测，减少规划与交接 Token', icon: Bot },
      { value: 'team', label: '专家团', description: '由制作人协调你选择的专家，可在下方勾选成员', icon: Users },
      { value: 'auto', label: '自动安排', description: '按需求安排专家，保留所选成员与验收配置', icon: Sparkles },
      { value: 'expert', label: '单个专家', description: '从「+ → 创作模式」中指定一位专业角色', icon: User },
    ]}/>
}

type Props = {
  engine: string
  mode: RunMode
  teamId: string
  roles: Role[]
  expertRoles: string[] | null
  onExperts: (roles: string[] | null) => void
  generation: GenerationOptions
  onGeneration: (options: GenerationOptions) => void
  route: ProductionRoute
  disabled?: boolean
}

export default function CreationCapabilities({ engine, mode, teamId, roles, expertRoles, onExperts,
  generation, onGeneration, route, disabled }: Props) {
  const available = roles.filter(role => role.id !== 'producer'
    && (!role.engines?.length || role.engines.includes(engine)) && (role.id !== 'playtester' || ['web', 'dsl'].includes(engine)))
  const selected = expertRoles ?? available.map(role => role.id)
  const toggle = (id: string) => onExperts(selected.includes(id) ? selected.filter(role => role !== id) : [...selected, id])
  const imageBlocked = route === 'html'
  const modelBlocked = route === 'html' || route === 'blender'
  const videoBlocked = route === 'html'
  return <div className="creation-capabilities">
    <fieldset className="creation-generators" disabled={disabled}>
      <legend>生成能力</legend>
      <label><input type="checkbox" checked={!imageBlocked && generation.image} disabled={imageBlocked}
        onChange={event => onGeneration({ ...generation, image: event.target.checked })}/><span>AI 生成图片</span></label>
      <label><input type="checkbox" checked={!modelBlocked && generation.model3d} disabled={modelBlocked}
        onChange={event => onGeneration({ ...generation, model3d: event.target.checked })}/><span>AI 生成 3D</span></label>
      <label><input type="checkbox" checked={generation.sfx !== false}
        onChange={event => onGeneration({ ...generation, sfx: event.target.checked })}/><span>AI 音效</span></label>
      <label><input type="checkbox" checked={generation.music !== false}
        onChange={event => onGeneration({ ...generation, music: event.target.checked })}/><span>AI 音乐</span></label>
      <label><input type="checkbox" checked={generation.tts !== false}
        onChange={event => onGeneration({ ...generation, tts: event.target.checked })}/><span>AI 语音</span></label>
      <label><input type="checkbox" checked={!videoBlocked && generation.video !== false} disabled={videoBlocked}
        onChange={event => onGeneration({ ...generation, video: event.target.checked })}/><span>AI 视频</span></label>
      <p>{route === 'html' ? 'HTML 程序化使用代码制作视觉资产。选择「项目引擎内制作」或「自动选择技术」可开启 AI 生图、3D 与视频。'
        : route === 'blender' ? '模型使用 Blender 制作；图片、音频与视频生成可独立选择。'
        : '开启后允许按需调用设置中的外部生成 API；关闭后改用现有资产或引擎原生能力。'}</p>
    </fieldset>
    {(mode === 'team' || mode === 'auto') && !teamId && <fieldset className="creation-experts" disabled={disabled}>
      <legend>参与专家</legend>
      <div className="creation-expert-actions"><button type="button" onClick={() => onExperts(available.map(role => role.id))}>全选</button>
        <button type="button" onClick={() => onExperts(available.filter(role => ['web_engineer', 'dsl_engineer', 'godot_engineer', 'engine_engineer', 'qa', 'playtester'].includes(role.id)).map(role => role.id))}>制作与验收</button></div>
      <div className="creation-expert-list">{available.map(role => <label key={role.id} title={role.description}>
        <input type="checkbox" checked={selected.includes(role.id)} onChange={() => toggle(role.id)}/><span>{role.name}</span>
      </label>)}</div>
      <p>制作人负责协调，只向勾选成员分配任务。未选独立 QA 或体验官时，由制作角色自行检查。</p>
      {selected.length === 0 && <p className="creation-capability-error" role="alert">请至少选择一位专家，或切换单智能体。</p>}
      {route === 'blender' && !selected.includes('modeler') && <p className="creation-capability-error" role="alert">Blender 制作需要勾选 3D 建模师。</p>}
    </fieldset>}
    {(mode === 'team' || mode === 'auto') && teamId && <p className="creation-capability-note">当前使用自定义专家团；在「+ → 创作模式」中编辑团队，或选择默认专家团后勾选本次成员。</p>}
  </div>
}
