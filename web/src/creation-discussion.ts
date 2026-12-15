import type { DiscussionRequest, DiscussionTurn, RunMode, TeamProfile } from './types.ts'

export type DiscussionPerspective = Pick<DiscussionRequest, 'mode' | 'expert_roles'>

export function discussionPerspective(mode: RunMode, role: string, selected?: string[], team?: TeamProfile): DiscussionPerspective {
  if (mode === 'agent') return {}
  if (mode === 'expert') return { mode, expert_roles: [role] }
  const members = mode === 'team' && team ? team.members.map(member => member.role).filter(id => id !== 'producer') : selected
  return members?.length ? { mode, expert_roles: members } : { mode }
}

const historyBudget = 32000
const turnLength = (turn: DiscussionTurn) => Array.from(turn.question).length + Array.from(turn.answer).length

export function discussionContext(turns: DiscussionTurn[]) {
  let remaining = historyBudget
  let first = turns.length
  while (first > 0 && turns.length - first < 12) {
    remaining -= turnLength(turns[first - 1])
    if (remaining < 0) break
    first--
  }
  return turns.slice(first)
}

/** Use spare context for older decisions when preparing a plan. Never cut a sentence or skip a later correction. */
export function earlierQuestions(turns: DiscussionTurn[], history: DiscussionTurn[]) {
  const earlier: string[] = []
  let remaining = Math.min(8000, history.reduce((size, turn) => size - turnLength(turn), historyBudget))
  for (let i = turns.length - history.length - 1; i >= 0 && earlier.length < 48; i--) {
    const question = turns[i].question
    remaining -= Array.from(question).length
    if (remaining < 0) break
    earlier.push(question)
  }
  return earlier.reverse()
}

export function discussionRequest(action: DiscussionRequest['action'], draft: string, turns: DiscussionTurn[],
  perspective: DiscussionPerspective = {}): DiscussionRequest {
  const history = discussionContext(turns)
  const body: DiscussionRequest = { action, history }
  if (perspective.mode) body.mode = perspective.mode
  if (perspective.expert_roles?.length) body.expert_roles = perspective.expert_roles
  if (action === 'chat') body.prompt = draft.trim()
  else if (history.length < turns.length) {
    const earlier = earlierQuestions(turns, history)
    if (earlier.length) body.earlier_questions = earlier
  }
  return body
}

export function productionDraft(answer: string) {
  const draft = `制作需求：\n${answer.trim()}`
  if (draft.length > 8000) throw Error('整理后的需求超过 8000 字，请先在对话中精简方案。')
  return draft
}
