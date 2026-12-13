import { useCallback, useEffect, useRef, useState } from 'react'
import { api, errMsg } from '../../api'
import type { Skill } from '../../types'

const projectSkillsChanged = 'ruojing:project-skills-changed'

export function notifyProjectSkillsChanged(projectId: string) {
  window.dispatchEvent(new CustomEvent(projectSkillsChanged, { detail: projectId }))
}

export function useComposerSkills(projectId?: string, teamId?: string) {
  const [skills, setSkills] = useState<Skill[] | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const loadId = useRef(0)
  const reload = useCallback(async () => {
    const id = ++loadId.current
    setLoading(true)
    setError('')
    try {
      const items = await api.skills(projectId, teamId)
      if (id === loadId.current) setSkills(items)
    } catch (e) {
      if (id === loadId.current) setError(errMsg(e))
    } finally {
      if (id === loadId.current) setLoading(false)
    }
  }, [projectId, teamId])
  useEffect(() => {
    setSkills(null)
    void reload()
    const refreshProject = (event: Event) => {
      if (event instanceof CustomEvent && event.detail === projectId) void reload()
    }
    window.addEventListener('focus', reload)
    window.addEventListener(projectSkillsChanged, refreshProject)
    return () => {
      ++loadId.current
      window.removeEventListener('focus', reload)
      window.removeEventListener(projectSkillsChanged, refreshProject)
    }
  }, [projectId, reload])
  return { skills, loading, error, reload }
}
