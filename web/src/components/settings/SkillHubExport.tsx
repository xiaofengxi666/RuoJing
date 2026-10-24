import { useState } from 'react'
import { Download, ExternalLink } from 'lucide-react'
import { api, errMsg } from '../../api'
import type { SkillFields } from '../../types'
import { Failure, Field } from './controls'

export default function SkillHubExport({ skill, disabled }: { skill: SkillFields; disabled: boolean }) {
  const [slug, setSlug] = useState(() => skill.name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 64).replace(/-+$/g, ''))
  const [author, setAuthor] = useState('')
  const [version, setVersion] = useState('1.0.0')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const valid = /^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(slug.trim())
    && !/^(con|prn|aux|nul|com[1-9]|lpt[1-9])$/.test(slug.trim())
    && !!author.trim() && /^[0-9]+\.[0-9]+\.[0-9]+$/.test(version.trim())
    && !!skill.name.trim() && !!skill.description.trim() && !!skill.instructions.trim()
  const download = async () => {
    if (busy || disabled || !valid) return
    setBusy(true); setError(''); setNotice('')
    const filename = `${slug.trim()}-${version.trim()}.zip`
    try {
      const blob = await api.exportSkillHub({ skill, slug: slug.trim(), author: author.trim(), version: version.trim() })
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a'); link.href = url; link.download = filename; link.click()
      window.setTimeout(() => URL.revokeObjectURL(url), 60000)
      setNotice(`已生成 ${filename}，可在 Agentic Hub 发布。`)
    } catch (e) { setError(errMsg(e)) } finally { setBusy(false) }
  }
  return <details className="skillhub-export">
    <summary>导出 Agentic Hub 技能包</summary>
    <p className="pref-hint">将当前指令打包为可分享的 Skill。需要的参考文件和工具，请在发布前补齐。</p>
    <fieldset disabled={busy || disabled} className="pref-fieldset">
      <div className="pref-form-grid">
        <Field label="发布标识" hint="最多 64 个小写英文字母、数字或单个连接号，例如 web-game-qa。">
          <input value={slug} maxLength={64} placeholder="web-game-qa" onChange={e => { setSlug(e.target.value); setNotice('') }}/>
        </Field>
        <Field label="作者署名"><input value={author} maxLength={80} placeholder="你的名字或团队名" onChange={e => { setAuthor(e.target.value); setNotice('') }}/></Field>
      </div>
      <Field label="发布版本" hint="使用三段数字，例如 1.0.0；独立于若境内的编辑版本。"><input value={version} maxLength={32} onChange={e => { setVersion(e.target.value); setNotice('') }}/></Field>
      <div className="pref-actions">
        <button type="button" className="btn" disabled={!valid || busy || disabled} onClick={() => void download()}><Download size={14}/>{busy ? '正在打包…' : '下载 Skill ZIP'}</button>
        <a href="https://agentichub.openjiuwen.com/" target="_blank" rel="noreferrer">打开 Agentic Hub<ExternalLink size={12}/></a>
      </div>
    </fieldset>
    {error && <Failure error={error}/>}
    {notice && <p className="pref-notice" role="status">{notice}</p>}
  </details>
}
