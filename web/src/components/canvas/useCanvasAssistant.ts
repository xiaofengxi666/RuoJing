import { useEffect, useMemo, useRef, useState } from 'react'
import { api, errMsg } from '../../api'
import { applyProposal, diffData, editSourceKey, nodeSummary, unionRects } from '../../canvas'
import type { Rect } from '../../canvas'
import { type MergeChoices } from '../../canvas-reliability'
import { refreshRuleReferences } from '../../canvas-workbench'
import { buildProcessTrail, expertLabelForNodeType, type AssistCardProgress } from '../../canvas-blueprint'
import { canvasAIContext } from '../../canvas-graph'
import { canvasProblems } from '../../canvas-diagnostics'
import type { CanvasModelPolicy, CanvasNode, CanvasProposal, Project, RunMode } from '../../types'
import { useToast } from '../../ui'
import type { RefObject } from 'react'
import type { useCanvasDelivery } from './useCanvasDelivery'
import type { CanvasDocument as Doc, CanvasNotice, DocumentState } from './canvas-stores'
import type { useCanvasHistory } from './useCanvasHistory'
import type { useCanvasEdits } from './useCanvasEdits'

type Options = {
  project: Project
  document: DocumentState
  changes: ReturnType<typeof useCanvasHistory>
  delivery: ReturnType<typeof useCanvasDelivery>
  docRef: RefObject<Doc>
  instructionRef: RefObject<HTMLTextAreaElement | null>
  rectOf: (node: CanvasNode) => Rect
  updateEditSources: ReturnType<typeof useCanvasEdits>['updateEditSources']
  setNotice: (notice: CanvasNotice) => void
}

export function useCanvasAssistant({
  project, document: state, changes, delivery, docRef, instructionRef, rectOf, updateEditSources, setNotice,
}: Options) {
  const { doc, selection, setSelection } = state
  const { fullDoc, mutate } = changes
  const { busy, setBusy, startRun } = delivery
  const toast = useToast()
  const [assistProgress, setAssistProgress] = useState<AssistCardProgress[]>([])
  const [processTrail, setProcessTrail] = useState('')
  const [proposalChoices, setProposalChoices] = useState<MergeChoices>({})
  const [instruction, setInstruction] = useState('')
  const [instructionTargets, setInstructionTargets] = useState<string[]>([])
  const [instructionTargetsLocked, setInstructionTargetsLocked] = useState(false)
  const [projectReply, setProjectReply] = useState<{ question: string; answer: string } | null>(null)
  const lastAskedQuestion = useRef('')
  const [modelPolicy, setModelPolicy] = useState<CanvasModelPolicy>('balanced')
  const [proposal, setProposal] = useState<(CanvasProposal & { base: Record<string, CanvasNode> }) | null>(null)
  const [proposalSelection, setProposalSelection] = useState<Set<string>>(new Set())
  const [aiFailures, setAiFailures] = useState<{ id: string; name: string; instruction: string; error: string }[]>([])
  useEffect(() => { setProposalChoices({}) }, [doc])
  const promptNodes = instructionTargets.map(id => doc.nodes.find(node => node.id === id)).filter((node): node is CanvasNode => !!node && node.type !== 'note')
  useEffect(() => {
    if (instruction.trim() || instructionTargetsLocked) return
    const selected = [...selection].filter(id => doc.nodes.some(node => node.id === id && node.type !== 'note'))
    setInstructionTargets(current => current.length === selected.length && current.every((id, index) => id === selected[index]) ? current : selected)
  }, [selection, doc.nodes, instruction, instructionTargetsLocked])
  function setAssistantInstruction(value: string) {
    if (value.trim()) {
      if (!instruction.trim()) setInstructionTargetsLocked(true)
    } else {
      setInstructionTargetsLocked(false)
    }
    setInstruction(value)
  }
  function projectAIContext(lastExchange = '') {
    const snapshot = fullDoc()
    const header = `项目「${project.name}」 · 画布有 ${snapshot.nodes.length} 个节点、${snapshot.edges.length} 条连线。\n${lastExchange}`
    return header + canvasAIContext(snapshot, new Set(), 6000 - header.length)
  }
  async function askAI(retry = false, requestedInstruction?: string) {
    const question = requestedInstruction ?? instruction.trim()
    if (busy || (!retry && !question)) return
    if (!retry) lastAskedQuestion.current = question
    const jobs = retry ? aiFailures.map(f => ({ node: docRef.current.nodes.find(n => n.id === f.id), instruction: f.instruction }))
      : instructionTargets.map(id => ({ node: docRef.current.nodes.find(node => node.id === id && node.type !== 'note'), instruction: question }))
    if (jobs.length > 30) { setNotice({ text: '每次最多对 30 个节点生成建议，请缩小选区' }); return }
    setBusy('assist'); setNotice(null)
    const failures: typeof aiFailures = []
    const results: { proposal: CanvasProposal; node: CanvasNode }[] = []
    try {
      if (!retry && !jobs.length) {
        setAssistProgress([{ id: '__project__', name: project.name, type: 'game', expert: '策划', status: 'drawing' }])
        const lastExchange = projectReply ? `上次提问：${projectReply.question}\n上次回答：${projectReply.answer.slice(0, 1500)}\n` : ''
        const reply = await api.assistCanvas(project.id, { instruction: question, nodes: [], context: projectAIContext(lastExchange), model_policy: modelPolicy })
        setAssistProgress([{ id: '__project__', name: project.name, type: 'game', expert: '策划', status: 'done' }])
        setProcessTrail(buildProcessTrail(reply.new_nodes.map(n => n.type)))
        setAiFailures([])
        setProposalChoices({})
        setProposalSelection(new Set(reply.new_nodes.map((_, i) => `new:${i}`)))
        setProposal(reply.new_nodes.length ? { ...reply, base: {} } : null)
        setProjectReply({ question, answer: reply.summary })
        if (instructionRef.current?.value.trim() === question) {
          setInstruction('')
          setInstructionTargetsLocked(false)
        }
        return
      }
      setAssistProgress(jobs.flatMap(j => j.node ? [{ id: j.node.id, name: j.node.name, type: j.node.type, expert: expertLabelForNodeType(j.node.type), status: 'queued' as const }] : []))
      const previous = retry ? proposal : null
      setProposalChoices({})
      const publishCompleted = () => {
        const changes = [...(previous?.changes ?? []), ...results.flatMap(r => r.proposal.changes)]
        const new_nodes = [...(previous?.new_nodes ?? []), ...results.flatMap(r => r.proposal.new_nodes)]
        const base = { ...(previous?.base ?? {}), ...Object.fromEntries(results.map(r => [r.node.id, r.node])) }
        if (changes.length || new_nodes.length) setProposal({
          summary: results.map(r => r.proposal.summary).join('；').slice(0, 1000), changes, new_nodes, base,
          usage: results.length === 1 ? results[0].proposal.usage : undefined,
        })
        let nextNewNodeIndex = (previous?.new_nodes.length ?? 0) + results.slice(0, -1).reduce((total, result) => total + result.proposal.new_nodes.length, 0)
        const completed = results.at(-1)
        const completedKeys = completed ? [
          ...completed.proposal.changes.map(change => change.id),
          ...completed.proposal.new_nodes.map(() => `new:${nextNewNodeIndex++}`),
        ] : []
        if (completedKeys.length) setProposalSelection(current => new Set([...current, ...completedKeys]))
        setProcessTrail(buildProcessTrail([...results.map(r => r.node.type), ...new_nodes.map(node => node.type)]))
      }
      // Bounded per-node requests preserve successful suggestions when another node fails.
      let next = 0
      await Promise.all(Array.from({ length: Math.min(3, jobs.length) }, async () => {
        while (next < jobs.length) {
          const job = jobs[next++], node = job.node && structuredClone(job.node)
          if (!node) continue
          setAssistProgress(cur => cur.map(item => item.id === node.id ? { ...item, status: 'drawing' } : item))
          const context = canvasAIContext(fullDoc(), new Set([node.id]))
          try {
            results.push({ node, proposal: await api.assistCanvas(project.id, { instruction: job.instruction, nodes: [node], context, model_policy: modelPolicy }) })
            publishCompleted()
            setAssistProgress(cur => cur.map(item => item.id === node.id ? { ...item, status: 'done' } : item))
          }
          catch (e) {
            const msg = errMsg(e)
            failures.push({ id: node.id, name: node.name, instruction: job.instruction, error: msg })
            setAssistProgress(cur => cur.map(item => item.id === node.id ? { ...item, status: 'failed', error: msg } : item))
          }
        }
      }))
      setAiFailures(failures)
      if (instructionRef.current?.value.trim() === question) {
        setInstruction('')
        setInstructionTargetsLocked(false)
      }
    } catch (e) {
      setNotice({ text: errMsg(e) })
    } finally {
      setBusy('')
    }
  }
  function acceptProposal() {
    if (!proposal || !selectedProposal || busy) return false
    const existing = new Set(canvasProblems(fullDoc()).map(p => `${p.id}:${p.message}`))
    if (preview?.problems.some(p => p.severity === 'error' && !existing.has(`${p.id}:${p.message}`))) { setNotice({ text: '建议引入了新的引用或连线错误，请取消相关建议后再采纳。' }); return false }
    if (proposalConflicts.some(c => !proposalChoices[c.path])) return false
    if (docRef.current.nodes.length + selectedProposal.new_nodes.length > 400) { setNotice({ text: '采纳后会超过 400 个节点，请减少新增建议' }); return false }
    const before = fullDoc()
    const chosen = before.nodes.filter(n => proposal.base[n.id])
    const box = unionRects(chosen.map(rectOf))
    const result = applyProposal(before, selectedProposal, box ? { x: box.x + box.w + 80, y: box.y } : { x: 0, y: 0 }, proposalChoices)
    mutate(() => result.doc)
    updateEditSources(current => {
      const next = { ...current }
      for (const node of result.doc.nodes) {
        const previous = before.nodes.find(candidate => candidate.id === node.id)
        if (!previous) {
          next[node.id] = { ...(next[node.id] ?? {}), '@node': 'ai' }
          continue
        }
        const changed = diffData(previous.data, node.data)
        const pendingKeys = new Set((previous.synced ? diffData(previous.synced, node.data) : changed).map(editSourceKey))
        const fields = { ...(next[node.id] ?? {}) }
        for (const diff of changed) {
          const field = editSourceKey(diff)
          if (pendingKeys.has(field)) fields[field] = 'ai'
          else delete fields[field]
        }
        if (Object.keys(fields).length) next[node.id] = fields
        else delete next[node.id]
      }
      return next
    })
    setSelection(new Set([...Object.keys(proposal.base), ...result.added]))
    const remaining = { ...proposal, changes: proposal.changes.filter(c => !proposalSelection.has(c.id)), new_nodes: proposal.new_nodes.filter((_,i) => !proposalSelection.has(`new:${i}`)) }
    setProposal(remaining.changes.length || remaining.new_nodes.length ? remaining : null)
    setProposalSelection(new Set())
    setProjectReply({ question: lastAskedQuestion.current, answer: proposal.summary })
    toast('已采纳 AI 建议，点「同步到游戏」生效')
    return true
  }
  function sendFollowup(question: string) {
    if (proposal) {
      const total = proposal.changes.length + proposal.new_nodes.length
      if (proposalSelection.size !== total) { setNotice({ text: '先选中全部建议，再用快捷追问开始下一轮。' }); return }
      if (!acceptProposal()) return
    }
    setAssistantInstruction(question)
    requestAnimationFrame(() => void askAI(false, question))
  }
  async function runDirect(mode: RunMode) {
    if (busy || !instruction.trim()) return
    setBusy('run'); setNotice(null)
    const details = promptNodes.length
      ? ['涉及的规则画布节点：', ...promptNodes.map(n => '- ' + nodeSummary(n)), '', '只改与这些节点相关的玩法与数值，其余保持不变。']
      : [projectAIContext()]
    const prompt = [`请按以下要求修改游戏「${project.name}」：${instruction.trim()}`, '', ...details, '改完自测确保游戏可正常运行。'].join('\n').slice(0, 7900)
    try {
      await startRun(prompt, { mode, quality: project.quality })
      setNotice({ text: '已交给专家修改游戏。完成后会在这里提示，预览台也会自动刷新。', run: true })
    } catch (e) {
      setNotice({ text: '启动专家失败：' + errMsg(e) })
    } finally {
      setBusy('')
    }
  }

  const proposed = new Set(proposal?.changes.map(c => c.id) ?? [])
  const selectedProposal = proposal ? { ...proposal, changes: proposal.changes.filter(c => proposalSelection.has(c.id)), new_nodes: proposal.new_nodes.filter((_,i) => proposalSelection.has(`new:${i}`)) } : null
  const preview = useMemo(() => {
    if (!proposal) return null
    const selected = { ...proposal, changes: proposal.changes.filter(c => proposalSelection.has(c.id)), new_nodes: proposal.new_nodes.filter((_,i) => proposalSelection.has(`new:${i}`)) }
    const box = unionRects(doc.nodes.filter(n => proposal.base[n.id]).map(rectOf))
    const result = applyProposal({ version: 1, ...doc }, selected, { x: box ? box.x + box.w + 80 : 0, y: box?.y ?? 0 }, proposalChoices)
    result.doc.nodes = refreshRuleReferences(result.doc.nodes)
    return { ...result, problems: canvasProblems(result.doc) }
  }, [proposal, proposalSelection, proposalChoices, doc])
  const proposalConflicts = selectedProposal ? applyProposal(fullDoc(), { ...selectedProposal, new_nodes: [] }, { x: 0, y: 0 }).conflicts : []

  return {
    instruction, setAssistantInstruction, setInstructionTargets, setInstructionTargetsLocked, promptNodes,
    projectReply, aiFailures, assistProgress, processTrail, modelPolicy, setModelPolicy, sendFollowup, askAI,
    runDirect, preview, proposal, setProposal, proposalSelection, setProposalSelection, acceptProposal,
    proposalChoices, setProposalChoices, proposalConflicts, proposed,
  }
}
