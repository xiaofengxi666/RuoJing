import { useRef, useState } from 'react'
import { Check, Download, FileJson, HardDrive, Upload } from 'lucide-react'
import type { Settings } from '../../types'
import { errMsg } from '../../api'
import Modal from '../shared/Modal'
import { Failure, Group } from './controls'
import { makeSettingsBackup, readSettingsBackup, SETTING_LABELS } from './settings-transfer'

export default function DataSettings({ value, onApply }: { value: Settings; onApply: (value: Settings) => void }) {
  const file = useRef<HTMLInputElement>(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [review, setReview] = useState<ReturnType<typeof readSettingsBackup> | null>(null)
  const [selected, setSelected] = useState<(keyof Settings)[]>([])
  const exportBackup = () => {
    const blob = new Blob([JSON.stringify(makeSettingsBackup(value), null, 2)], { type: 'application/json;charset=utf-8' })
    const url = URL.createObjectURL(blob), link = document.createElement('a')
    link.href = url; link.download = `ruojing-settings-${new Date().toISOString().slice(0, 10)}.json`; link.click()
    window.setTimeout(() => URL.revokeObjectURL(url), 1000)
    setNotice('设置备份已导出，未包含 API Key。')
  }
  const importBackup = async (input: File) => {
    setError(''); setNotice('')
    try {
      if (!/\.json$/i.test(input.name) || input.size > 1024 * 1024) throw new Error('请选择不超过 1 MB 的 JSON 设置备份。')
      const result = readSettingsBackup(await input.text(), value)
      if (!result.sections.length) { setNotice('备份与当前设置一致，无需导入。'); return }
      setReview(result); setSelected(result.sections)
    } catch (e) { setError(errMsg(e)) }
  }
  return <>
    <div className="pref-callout"><HardDrive size={22}/><div><strong>你的工作习惯，也值得好好保存</strong><p>备份创作偏好、模型参数、引擎路径与长期记忆。自定义 Skill 和知识文档可在各自页面导出。</p></div></div>
    {error && <Failure error={error}/>}{notice && <p className="pref-notice" role="status">{notice}</p>}
    <Group title="导出设置" description="导出当前表单的配置与记忆为 JSON 文件，API Key 不包含在备份中。"><div className="settings-transfer-row"><span className="settings-file-icon"><FileJson size={25}/></span><div><strong>若境设置备份</strong><p>适合迁移工作习惯，或在调整参数前留一份副本。</p></div><button className="btn" onClick={exportBackup}><Download size={15}/>导出备份</button></div></Group>
    <Group title="从备份导入" description="先选择要应用的分类，再保存设置。选中的记忆分类会替换当前记忆列表。"><div className="settings-import-zone"><Upload size={26}/><strong>选择一份若境设置备份</strong><span>JSON 文件 · 最大 1 MB</span><button className="btn" onClick={() => file.current?.click()}>选择备份文件</button><input ref={file} type="file" accept=".json,application/json" hidden onChange={e => { const input = e.target.files?.[0]; e.target.value = ''; if (input) void importBackup(input) }}/></div><p className="pref-hint">导入文件中的 API Key 会被忽略。服务地址发生变化时，会清空对应密钥，请在模型设置中重新填写。</p></Group>
    {review && <Modal title="预览要导入的设置" onClose={() => setReview(null)} footer={<><button className="btn" onClick={() => setReview(null)}>取消</button><button className="btn primary" disabled={!selected.length} onClick={() => { const next = structuredClone(value); for (const key of selected) Object.assign(next, { [key]: review.next[key] }); onApply(next); setReview(null); setNotice('备份已填入表单。检查设置后，点击下方「保存设置」生效。') }}><Check size={15}/>应用到表单</button></>}><p className="pref-hint">以下分类与当前配置不同，勾选后应用。尚未保存的同类修改会被替换。</p><div className="settings-import-options">{review.sections.map(key => <label key={key}><input type="checkbox" checked={selected.includes(key)} onChange={e => setSelected(list => e.target.checked ? [...list, key] : list.filter(k => k !== key))}/><span><strong>{SETTING_LABELS[key]}</strong><small>{key === 'memory' ? `${review.next.memory.items.length} 条记忆 · 替换当前列表` : key === 'llm' ? `${review.next.llm.model} · ${review.next.llm.base_url}` : '应用备份中的该类设置'}</small></span></label>)}</div></Modal>}
  </>
}
