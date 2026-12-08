import { useCallback, useEffect, useRef, useState } from 'react'
import { api, errMsg } from '../../api'
import type { Skill } from '../../types'

export function useComposerSkills(projectId?: string) {
  const [skills, setSkills] = useState<Skill[] | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const loadId = useRef(0)
  const reload = useCallback(async () => {
    const id = ++loadId.current
    setLoading(true)
    setError('')
    try {
      const items = await api.skills(projectId)
      if (id === loadId.current) setSkills(items)
    } catch (e) {
      if (id === loadId.current) setError(errMsg(e))
    } finally {
      if (id === loadId.current) setLoading(false)
    }
  }, [projectId])
  useEffect(() => {
    void reload()
    window.addEventListener('focus', reload)
    return () => { ++loadId.current; window.removeEventListener('focus', reload) }
  }, [reload])
  return { skills, loading, error, reload }
}
