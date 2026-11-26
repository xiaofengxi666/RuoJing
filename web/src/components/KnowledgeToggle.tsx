import { useState } from 'react'
import { BookOpen } from 'lucide-react'
import { ComposerChip, type PlusEntry } from './ComposerPlusMenu'

export function useKnowledgeToggle(disabled?: boolean) {
  const [enabled, setEnabled] = useState(false)
  const entry: PlusEntry = { kind: 'toggle', id: 'knowledge', label: '使用知识库', icon: BookOpen, checked: enabled,
    disabled, onChange: setEnabled, description: '本次任务按需引用已发布知识；关闭不影响资料同步、Skill 或项目记忆' }
  const chip = enabled && <ComposerChip icon={BookOpen} label="知识库" disabled={disabled} onRemove={() => setEnabled(false)}/>
  return { enabled, entry, chip, reset: () => setEnabled(false) }
}
