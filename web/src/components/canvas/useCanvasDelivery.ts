import { useRef, useState } from 'react'
import { api, errMsg, saveDownload } from '../../api'
import { useMeta } from '../../meta'
import { canvasGameInputs, canvasGameRequest } from '../../canvas-production'
import { acknowledgeSync, directChanges, emptyDoc, editSourceKey, pendingChanges, syncPrompt } from '../../canvas'
import type { CanvasEditSource, Diff, WrittenBindings } from '../../canvas'
import { canvasRunProgress, same } from '../../canvas-reliability'
import { RUN_STATUS_LABEL } from '../../feed'
import { usesCanvasRuntime } from '../../canvas-rules'
import type { CanvasDoc, Project, Run } from '../../types'
import { engineerFor, useToast, type Tab } from '../../ui'
import { useGameWatch } from './CanvasPreview'
import { type RunOptions, type SyncOptions } from './CanvasSyncDialog'
import { useCanvasRunJournal, type TrackedRun } from './useCanvasRunJournal'
import type { Dispatch, RefObject, SetStateAction } from 'react'
import type { CanvasDocument as Doc, CanvasNotice, ViewState } from './canvas-stores'
import type { useCanvasHistory } from './useCanvasHistory'
import type { useCanvasEdits } from './useCanvasEdits'

type Options = {
  project: Project
  initialRunId?: string
  conversationRunId?: string
  setConversationRunId: (id?: string) => void
  setConversationOpen: (open: boolean) => void
  onOpenConversation: (pid: string, runId?: string) => void
  onOpenProject: (pid: string, tab?: Tab, runId?: string) => void
  setPanel: ViewState['setPanel']
  changes: ReturnType<typeof useCanvasHistory>
  editSourcesRef: ReturnType<typeof useCanvasEdits>['editSourcesRef']
  docRef: RefObject<Doc>
  setNodeRun: Dispatch<SetStateAction<Record<string, string>>>
  setNotice: (notice: CanvasNotice) => void
}

export function useCanvasDelivery({
  project, initialRunId, conversationRunId, setConversationRunId, setConversationOpen,
  onOpenConversation, onOpenProject, setPanel, changes, editSourcesRef, docRef, setNodeRun, setNotice,
}: Options) {
  const toast = useToast()
  const { fullDoc, setDoc, saver, recovering, flushSave, setDraftError, clearHistory } = changes
  const { settings } = useMeta()
  const gameStarting = useRef(false)
  const [busy, setBusy] = useState<'' | 'extract' | 'assist' | 'run' | 'sync'>('')
  const [syncing, setSyncing] = useState(false)
  const [lastTuningSync, setLastTuningSync] = useState<{
    version: string
    fields: { nodeId: string; diff: Extract<Diff, { kind: 'value' }>; source: CanvasEditSource }[]
  } | null>(null)
  const [runSnapshots, setRunSnapshots] = useState<Record<string, Run>>({})
  const [executionRefresh, setExecutionRefresh] = useState({ version: 0, changedAt: 0 })
  // 交给专家：记下画布发起的运行，结束时提示并刷新预览台
  const { tracked, trackRun, reconcileRun } = useCanvasRunJournal({
    pid: project.id, recovering, flushSave, onDraftError: setDraftError,
    onStart(id, record) {
      setConversationRunId(id)
      setDoc({ ...docRef.current, nodes: docRef.current.nodes.map(n => record.ids.includes(n.id) ? { ...n, evidence: { run_id: id, task_ids: [] } } : n) })
      setNodeRun(current => ({ ...current, ...Object.fromEntries(record.ids.map(id => [id, 'queued'])) }))
    },
    onProgress: applyRunResult,
  })

  function applyRunResult(run: Run, record: TrackedRun) {
    const { states, settled, suspended, done, acknowledgeAll } = canvasRunProgress(run, record.ids, record.all)
    const tasks = run.tasks ?? []
    setNodeRun(current => ({ ...current, ...states }))
    setRunSnapshots(current => ({ ...current, [run.id]: run }))
    if (suspended) {
      setNotice({ text: '执行待恢复，修改仍待同步。请在制作记录中处理中断并继续，恢复记录已保留。', run: true })
      return false
    }
    if (!settled) return false
    if (acknowledgeAll || done.size) {
      const next = acknowledgeSync(fullDoc(), record.snapshot, {}, done, acknowledgeAll)
      setDoc(next)
      clearHistory()
    }
    setDoc({ ...docRef.current, nodes: docRef.current.nodes.map(n => record.ids.includes(n.id) ? { ...n, evidence: { run_id: run.id,
      task_ids: tasks.filter(t => !t.superseded && (record.all || t.canvas_node_ids?.includes(n.id))).map(t => t.id) } } : n) })
    setExecutionRefresh(v => ({ version: v.version + 1, changedAt: Date.now() }))
    const failed = record.ids.filter(id => !done.has(id))
    if (failed.length || run.status !== 'completed') {
      setNotice({ text: `执行${RUN_STATUS_LABEL[run.status]}，未完成的修改仍待同步。可查看原因后重试。`, retry: record.all ? undefined : failed, run: true })
    } else {
      toast('修改已生效，可以开始试玩验证')
      setNotice({ text: '修改已生效。请在预览台试玩确认；修改完成不代表试玩验证通过。', extract: true })
    }
    return true
  }

  /** Save first; the server compiles exactly the acknowledged revision. */
  async function startCanvasRun(prompt: string, options: RunOptions, nodeIds?: string[], submitted?: CanvasDoc) {
    if (tracked.size) throw new Error('请等待当前执行完成后再运行')
    const saved = await flushSave()
    if (submitted && !same(saved.doc, submitted)) throw new Error('保存期间画布又有修改，请检查最新内容后重新同步')
    const ids = nodeIds ?? pendingChanges(saved.doc).flatMap(item => item.kind === 'removed' ? [] : [item.node.id])
    const result = await api.runCanvas(project.id, {
      node_ids: ids, expected_revision: saved.revision, prompt,
      team_id: options.mode === 'team' ? options.teamId : undefined,
      skill_ids: options.skillIds?.length ? options.skillIds : undefined,
      quality: project.engine === 'web' ? options.quality : undefined,
      knowledge_enabled: options.knowledgeEnabled ?? false,
      review_plan: options.reviewPlan ?? false,
    }).catch(e => { if ((e as { status?: number }).status === 409) saver.blockConflict(e); throw e })
    trackRun(result.run_id, { snapshot: saved.doc, ids: [...new Set(result.canvas.tasks.flatMap(task => task.node_ids))], all: false })
    return result
  }

  async function startRun(prompt: string, options: RunOptions, submitted?: CanvasDoc, nodeIds?: string[]) {
    if (tracked.size) throw new Error('请等待当前执行完成后再运行')
    const saved = await flushSave()
    if (submitted && !same(saved.doc, submitted)) throw new Error('保存期间画布又有修改，请检查最新内容后重新同步')
    const run = await api.createRun(project.id, {
      prompt, mode: options.mode, expected_canvas_revision: saved.revision,
      attachments: options.attachments,
      role: options.mode === 'expert' ? engineerFor(project.engine) : undefined,
      team_id: options.mode === 'team' && options.teamId ? options.teamId : undefined,
      skill_ids: options.skillIds?.length ? options.skillIds : undefined,
      quality: project.engine === 'web' ? options.quality : undefined,
      workflow: options.workflow ?? 'auto',
      workflow_steps: options.workflow === 'custom' ? options.workflowSteps : undefined,
      knowledge_enabled: options.knowledgeEnabled ?? false,
      review_plan: options.reviewPlan ?? false,
    }).catch(e => { if ((e as { status?: number }).status === 409) saver.blockConflict(e); throw e })
    // A game-node run acknowledges only the connected design captured at submission.
    const snapshot = submitted && nodeIds ? { ...submitted, nodes: submitted.nodes.filter(node => nodeIds.includes(node.id)), removed: [] } : submitted ?? emptyDoc()
    trackRun(run.id, { snapshot, ids: nodeIds ?? (submitted
      ? pendingChanges(submitted).flatMap(item => item.kind === 'removed' ? [] : [item.node.id]) : []), all: !!submitted })
  }
  async function makeGame(id: string, download = false) {
    if (gameStarting.current || busy || watch.running) throw new Error('请等待当前制作任务完成。')
    gameStarting.current = true; setBusy('run')
    try {
      const saved = await flushSave()
      const request = canvasGameRequest(saved.doc, id, await api.assets(project.id), project.engine)
      if (download) {
        if (!saved.revision) throw new Error('请先保存画布')
        const blob = await api.downloadCanvasDesign(project.id, {game_id:id, expected_revision:saved.revision, node_ids:request.designNodeIds, prompt:request.prompt})
        saveDownload(blob, (saved.doc.nodes.find(n => n.id === id)?.name || project.name) + '-设计包.zip')
        return
      }
      let prompt = request.prompt
      if (project.engine === 'web') {
        if (!saved.revision) throw new Error('请先保存画布')
        const { path } = await api.exportCanvasRuntime(project.id, id, saved.revision, !request.usesRuntime)
        if (path) prompt += '\n画布运行时模块（游戏目录内）：' + path
      }
      await startRun(prompt, { mode: settings?.creation.mode ?? 'agent', attachments: request.attachments, quality: project.quality }, saved.doc, request.nodeIds)
      setNotice({ text: '已按游戏节点及连入的素材和规则开始制作。', run: true })
      toast('已按连线开始制作，可在顶部查看进度')
    } finally { gameStarting.current = false; setBusy('') }
  }
  const watched = useGameWatch(project.id, id => { void reconcileRun(id) }, id => { void reconcileRun(id) })
  const watch = { ...watched, running: Math.max(watched.running, tracked.size), version: watched.version + executionRefresh.version,
    changedAt: Math.max(watched.changedAt, executionRefresh.changedAt) }
  async function retryNodes(ids: string[]) {
    if (!ids.length) return
    setBusy('run'); setNotice(null)
    try {
      await startCanvasRun('重跑规则画布中没有执行成功的节点', { mode: 'team', quality: project.quality }, ids)
      setNotice({ text: '已重新提交失败的画布节点。', run: true })
    } catch (e) {
      setNotice({ text: '重跑失败：' + errMsg(e) })
    } finally {
      setBusy('')
    }
  }
  async function fixFromPreview(prompt: string) {
    setBusy('run'); setNotice(null)
    try {
      await startRun(prompt, { mode: 'expert' })
      setNotice({ text: '已把运行错误交给专家修复，修好后预览台会自动刷新。', run: true })
    } catch (e) {
      setNotice({ text: '启动专家失败：' + errMsg(e) })
    } finally {
      setBusy('')
    }
  }

  function openConversationRun(runId?: string) {
    setConversationRunId(runId)
    setConversationOpen(true)
    onOpenConversation(project.id, runId)
  }
  async function openProjectConversation() {
    let runId = conversationRunId ?? initialRunId
    if (watch.running) {
      try { runId = (await api.activeRuns(project.id))[0]?.id ?? runId }
      catch { /* The conversation remains available if active-run lookup is temporarily offline. */ }
    }
    openConversationRun(runId)
  }
  function openConversationTab(tab: Tab) {
    setConversationOpen(false)
    if (tab === 'play') setPanel('preview')
    else onOpenProject(project.id, tab)
  }

  // 同步到游戏
  async function writeDirect(snapshot: CanvasDoc, expectedRevision: string | null) {
    const pending = pendingChanges(snapshot)
    const direct = directChanges(pending)
    const anchors: WrittenBindings = {}
    const failures: string[] = []
    if (!direct.length) return { anchors, failures, rejectedParameter: false }
    const sources = editSourcesRef.current
    const result = await api.applyCanvas(project.id, direct,
      `画布数值同步（${direct.length} 项）`, expectedRevision)
      .catch(e => { if ((e as { status?: number }).status === 409) saver.blockConflict(e); throw e })
    for (const r of result.results) {
      if (r.ok && r.binding) anchors[r.id] = r.binding
      else if (r.ok && r.anchor) anchors[r.id] = r.anchor
      else failures.push(r.error ?? '写入失败')
    }
    if (result.preview_error) failures.push('源码已写入，预览构建失败：' + result.preview_error)
    if (result.version_id && result.files.includes('tuning.json')) {
      const fields = pending.flatMap(change => change.kind === 'node' ? change.diffs.flatMap(diff => {
        if (diff.kind !== 'value' || !diff.item.binding || !('parameter' in diff.item.binding)
            || !Object.hasOwn(anchors, `${change.node.id}.${diff.item.id}`)) return []
        return [{ nodeId: change.node.id, diff, source: sources[change.node.id]?.[editSourceKey(diff)] ?? 'user' }]
      }) : [])
      if (fields.length) setLastTuningSync({ version: result.version_id, fields })
    }
    return { anchors, failures, rejectedParameter: direct.some(c => 'parameter' in c && !Object.hasOwn(anchors, c.id)) }
  }
  /** 工程台的「直写」：只写入可直写的数值，其余改动继续留在待同步里。 */
  async function quickApply() {
    setBusy('sync'); setNotice(null)
    try {
      if (tracked.size) throw new Error('请等待当前执行完成后再同步')
      const { doc: snapshot, revision: expectedRevision } = await flushSave()
      const { anchors, failures } = await writeDirect(snapshot, expectedRevision)
      const written = Object.keys(anchors).length
      if (written) {
        // 与 sync 相同：写入后的锚点不进入撤销栈。
        setDoc(acknowledgeSync(fullDoc(), snapshot, anchors))
        clearHistory()
        toast(`${written} 个数值已直接写入游戏`)
      }
      if (failures.length) setNotice({ text: `未完成：${[...new Set(failures)].join('；')}` })
    } catch (e) {
      setNotice({ text: '写入失败：' + errMsg(e) })
    } finally {
      setBusy('')
    }
  }
  async function sync(options: SyncOptions) {
    setBusy('sync'); setNotice(null)
    try {
      if (tracked.size) throw new Error('请等待当前执行完成后再同步')
      const { extra, ...runOptions } = options
      const { doc: snapshot, revision: expectedRevision } = await flushSave()
      const changes = pendingChanges(snapshot)
      const { anchors, failures, rejectedParameter } = await writeDirect(snapshot, expectedRevision)
      // Acknowledge only the values actually written, before attempting any expert run.
      const submitted = acknowledgeSync(snapshot, snapshot, anchors)
      setDoc(acknowledgeSync(fullDoc(), snapshot, anchors))
      if (Object.keys(anchors).length) clearHistory()
      if (rejectedParameter) {
        setNotice({ text: ['玩法参数仍待同步', ...new Set(failures)].join(' · ') })
        setSyncing(false)
        return
      }
      // 只有真正需要专家处理的节点才进入画布工作流；直写成功的数值不再单独排任务。
      const expertIds = changes.flatMap(item => {
        if (item.kind === 'removed') return []
        if (item.kind === 'added') return [item.node.id]
        return item.diffs.some(diff => !(diff.kind === 'value' && Object.hasOwn(anchors, `${item.node.id}.${diff.item.id}`)))
          ? [item.node.id] : []
      })
      const hasRemoved = changes.some(item => item.kind === 'removed')
      const canvasWorkflow = runOptions.mode === 'team' && expertIds.some(id => snapshot.nodes.find(n => n.id === id)?.type !== 'game') && !hasRemoved
      const changed = new Set(changes.flatMap(c => c.kind === 'removed' ? [] : [c.node.id]))
      const modules: string[] = []
      if (project.engine === 'web') {
        const targets = snapshot.nodes.filter(n => n.type === 'game').flatMap(game => {
          const { nodes } = canvasGameInputs(snapshot, game.id)
          return hasRemoved || nodes.some(n => changed.has(n.id)) ? [{ game, existingOnly: !nodes.some(usesCanvasRuntime) }] : []
        })
        if (targets.length) {
          const saved = await flushSave()
          if (!saved.revision || !same(saved.doc, submitted)) throw Error('画布已修改，请按当前版本重新同步')
          for (const { game, existingOnly } of targets) {
            const { path } = await api.exportCanvasRuntime(project.id, game.id, saved.revision, existingOnly)
            if (path) modules.push(game.name + ' · ' + path)
          }
        }
      }
      // The workflow carries the complete design in each compiled task. Avoid
      // duplicating/truncating a large canvas in the run's short summary prompt.
      let prompt = canvasWorkflow ? `按已保存的规则画布执行选中的 ${expertIds.length} 个节点。${extra.trim() ? '\n补充要求：' + extra.trim() : ''}`
        : syncPrompt(project.name, changes, new Set(Object.keys(anchors)), extra)
      if (modules.length && prompt) prompt += '\n游戏入口接入已生成的 createCanvasRuntime，页面传入同一实例。模块路径：\n' + modules.join('\n')
      let started = false
      if (prompt) {
        try {
          if (canvasWorkflow) {
            try {
              await startCanvasRun(prompt, runOptions, expertIds, submitted)
            } catch (e) {
              // 画布里只剩游戏描述等无法编译的节点时，退回原来的专家团同步。
              if ((e as { status?: number }).status !== 400 || !errMsg(e).includes('没有可执行节点')) throw e
              await startRun(prompt, runOptions, submitted)
            }
          } else {
            await startRun(prompt, runOptions, submitted)
          }
          started = true
        } catch (e) {
          failures.push('启动专家失败：' + errMsg(e))
        }
      }
      setSyncing(false)
      const written = Object.keys(anchors).length
      const parts = [written && `${written} 个数值已直接写入游戏`, started && '其余改动已交给专家'].filter(Boolean)
      if (parts.length) toast(parts.join('，'))
      // 直写的数值立即生效：切到预览台马上试玩。
      if (written) setPanel('preview')
      if (failures.length || started) {
        const running = started
          ? (runOptions.reviewPlan ? '画布工作流已提交，确认计划后开始执行。' : '专家正在按画布工作流修改游戏，完成后预览台会自动刷新。')
          : ''
        setNotice({ text: [running, failures.length ? `未完成：${[...new Set(failures)].join('；')}` : ''].filter(Boolean).join(' '), run: started })
      }
    } catch (e) {
      setSyncing(false)
      setNotice({ text: '同步失败：' + errMsg(e) })
    } finally {
      setBusy('')
    }
  }

  async function restoreCanvasVersion(id: string, expected: string) {
    if (tracked.size) throw Error('请先结束当前画布运行')
    await flushSave()
    await api.restoreVersion(project.id, id, expected)
    setDoc({ ...docRef.current, nodes: docRef.current.nodes.map(n => n.type === 'note' ? n : { ...n, synced: null }) })
    clearHistory()
    setExecutionRefresh(v => ({ version: v.version + 1, changedAt: Date.now() }))
    await flushSave()
    setNotice({ text: '工程版本已恢复并备份恢复前源码。画布设计已保留，请从游戏增量读取核对。' })
  }

  return {
    busy, setBusy, syncing, setSyncing, sync, quickApply, lastTuningSync, setLastTuningSync,
    tracked, runSnapshots, retryNodes, makeGame, watch, startRun, fixFromPreview, restoreCanvasVersion,
    openProjectConversation, openConversationRun, openConversationTab,
  }
}
