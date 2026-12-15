import { useEffect, useRef, useState } from 'react'
import { api, errMsg } from '../../api'
import { discussionRequest, productionDraft, type DiscussionPerspective } from '../../creation-discussion'
import { useMeta } from '../../meta'
import type { DiscussionRequest, DiscussionTurn } from '../../types'

type Action = DiscussionRequest['action']

export function useHomeDiscussion() {
  const { llm, settings, cloudModel } = useMeta()
  const [draft, setDraft] = useState('')
  const [turns, setTurns] = useState<DiscussionTurn[]>([])
  const [pending, setPending] = useState<Action | null>(null)
  const [error, setError] = useState('')
  const request = useRef<AbortController | null>(null)
  // Reopening a preview for the same discussion should not charge for a second model call.
  const prepared = useRef<{ key: string; text: string } | null>(null)

  useEffect(() => () => request.current?.abort(), [])

  const ask = async (action: Action, perspective: DiscussionPerspective) => {
    if (request.current || (action === 'chat' ? !draft.trim() : !turns.length)) return
    const key = JSON.stringify([llm?.model, settings?.llm.reasoning_effort, cloudModel?.active, perspective])
    setError('')
    if (action === 'handoff' && prepared.current?.key === key) return prepared.current.text
    const controller = new AbortController()
    request.current = controller
    setPending(action)
    try {
      const turn = await api.discuss(discussionRequest(action, draft, turns, perspective), controller.signal)
      if (controller.signal.aborted) return
      if (action === 'handoff') {
        const text = productionDraft(turn.answer)
        prepared.current = { key, text }
        return text
      }
      prepared.current = null
      setTurns(previous => [...previous, turn])
      if (action === 'chat') setDraft('')
    } catch (failure) {
      if (!controller.signal.aborted) setError(errMsg(failure))
    } finally {
      if (request.current === controller) {
        request.current = null
        setPending(null)
      }
    }
  }

  const stop = () => {
    request.current?.abort()
    request.current = null
    setPending(null)
  }
  const reset = () => {
    prepared.current = null
    setTurns([])
    setError('')
  }
  return { draft, setDraft, turns, pending, error, ask, stop, reset }
}
