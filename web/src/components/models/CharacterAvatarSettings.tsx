import { useState } from 'react'
import type { CharacterAvatarMeta } from '../../types'

export default function CharacterAvatarSettings({ value, upgrade = false, disabled, submit }: {
  value?: CharacterAvatarMeta | null; upgrade?: boolean; disabled: boolean; submit: (meta: CharacterAvatarMeta) => void
}) {
  const [form, setForm] = useState<CharacterAvatarMeta>(value ?? { name: '', authors: [], avatar_permission: 'onlyAuthor',
    commercial_usage: 'personalNonProfit', allow_redistribution: false, modification: 'prohibited', copyright_information: '', third_party_licenses: '' })
  return <form className="cw-avatar-settings" onSubmit={e => { e.preventDefault(); submit(form) }}><h3>{upgrade ? '继续制作 VRM 角色' : 'VRM 模型信息与使用条件'}</h3>
    <p className="cw-muted">{upgrade ? '保留此 GLB 版本，新建版本继续制作表情、MToon 和摆动物理。' : '制作前填写作者和使用条件，导出时与模型一起保存。修改已制作的信息需从此阶段建立新版本。'}</p>
    <fieldset disabled={disabled}><label>模型名称<input required maxLength={100} aria-label="VRM 模型名称" value={form.name} onChange={e => setForm(s => ({ ...s, name: e.target.value }))} /></label>
      <label>作者（多人用逗号分隔）<input required maxLength={1000} aria-label="VRM 作者" value={form.authors.join(', ')} onChange={e => setForm(s => ({ ...s, authors: e.target.value.split(/[,，]/).map(n => n.trim()) }))} /></label>
      <label>谁可以使用此形象<select value={form.avatar_permission} onChange={e => setForm(s => ({ ...s, avatar_permission: e.target.value as CharacterAvatarMeta['avatar_permission'] }))}><option value="onlyAuthor">仅作者</option><option value="onlySeparatelyLicensedPerson">获得单独许可的人</option><option value="everyone">所有人</option></select></label>
      <label>商业用途<select value={form.commercial_usage} onChange={e => setForm(s => ({ ...s, commercial_usage: e.target.value as CharacterAvatarMeta['commercial_usage'] }))}><option value="personalNonProfit">个人非营利</option><option value="personalProfit">个人营利</option><option value="corporation">包含企业商业用途</option></select></label>
      <label>修改权限<select value={form.modification} onChange={e => setForm(s => ({ ...s, modification: e.target.value as CharacterAvatarMeta['modification'] }))}><option value="prohibited">不许可修改</option><option value="allowModification">允许修改</option><option value="allowModificationRedistribution">允许修改并再分发</option></select></label>
      <label className="cw-toggle"><input type="checkbox" checked={form.allow_redistribution} onChange={e => setForm(s => ({ ...s, allow_redistribution: e.target.checked }))} />允许再分发原模型</label>
      <label>版权信息<textarea rows={2} maxLength={2000} value={form.copyright_information} onChange={e => setForm(s => ({ ...s, copyright_information: e.target.value }))} /></label>
      <label>第三方素材许可<textarea rows={2} maxLength={4000} value={form.third_party_licenses} onChange={e => setForm(s => ({ ...s, third_party_licenses: e.target.value }))} /></label>
      <button type="submit" className="cw-primary" disabled={!form.name.trim() || !form.authors.length || form.authors.some(a => !a.trim())}>{upgrade ? '建立 VRM 制作版本' : '保存模型信息'}</button>
    </fieldset></form>
}
