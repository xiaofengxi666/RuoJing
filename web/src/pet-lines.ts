import type { RuoEvent } from './types.ts'

/**
 * 悬浮星灵的播报：把项目事件翻译成一句话和一个动作。
 * 只挑创作者关心的节点（规划、待确认、验收、任务完成、运行结束），流式输出、工具调用等过程事件不出声。
 */

/** tilt 歪头；breeze 发梢被风吹起；lift 把水晶球捧出来晃一晃 */
export type PetMotion = 'tilt' | 'breeze' | 'lift'
/** alert：需要创作者过目的节点（待确认、运行结束），铃铛上计未读；其余进展只记进消息列表 */
export type PetCue = { text: string; motion?: PetMotion; alert?: boolean }

type PetTask = { title: string; role: string; done: boolean }
type PetRun = { status: string; tasks: Record<string, PetTask> }
/** 按运行记住任务标题与进度；排队中的运行和正在制作的运行事件会交错，所以不能只记一个 */
export type PetState = Record<string, PetRun>

const KEEP_RUNS = 4
const TITLE_MAX = 16

const RUN_CUES: Record<string, PetCue> = {
  planning: { text: '制作人正在拆解需求，稍等一下～', motion: 'breeze' },
  awaiting_approval: { text: '计划拟好啦，等你确认～', motion: 'lift', alert: true },
  completed: { text: '制作完成！快去看看成果吧～', motion: 'lift', alert: true },
  incomplete: { text: '这一轮没能全部完成，去看看制作记录吧', alert: true },
  failed: { text: '运行失败了……制作记录里有原因', alert: true },
  interrupted: { text: '运行中断了，等你回来恢复', alert: true },
}

const short = (title: string) => (title.length > TITLE_MAX ? title.slice(0, TITLE_MAX) + '…' : title)

export function petReact(state: PetState, ev: RuoEvent): { state: PetState; cue: PetCue | null } {
  if (!ev.run_id) return { state, cue: null }
  const run: PetRun = state[ev.run_id] ?? { status: '', tasks: {} }
  let next = run
  let cue: PetCue | null = null

  if (ev.type === 'run.status') {
    const status = String(ev.data.status ?? '')
    if (status !== run.status) {
      next = { ...run, status }
      // 进入 running 不单独出声：紧挨着的 plan.created 已经说过"开工"
      cue = RUN_CUES[status] ?? null
    }
  } else if (ev.type === 'plan.created') {
    const first = !Object.keys(run.tasks).length
    const tasks: Record<string, PetTask> = {}
    for (const task of Array.isArray(ev.data.tasks) ? ev.data.tasks : []) {
      if (!task?.id || task.superseded) continue
      tasks[task.id] = { title: String(task.title ?? ''), role: String(task.role ?? ''), done: task.status === 'completed' }
    }
    next = { ...run, tasks }
    const total = Object.keys(tasks).length
    // 补救、交叉复核、补充要求都会重新下发计划，只有第一次算"规划完成"
    cue = first ? { text: `规划完成，共 ${total} 个任务，专家团开工啦～`, motion: 'breeze' } : { text: '计划有调整，专家团继续推进～' }
  } else if (ev.type === 'task.status' && ev.task_id) {
    const status = String(ev.data.status ?? '')
    const known = run.tasks[ev.task_id]
    const role = known?.role || ev.agent || ''
    const name = known?.title ? `「${short(known.title)}」` : ''
    if (status === 'running') {
      if (role === 'qa') cue = { text: 'QA 开始验收了，有点紧张……' }
      else if (role === 'playtester') cue = { text: '试玩员进场，开始试玩啦～' }
    } else if (status === 'completed') {
      if (known && !known.done) next = { ...run, tasks: { ...run.tasks, [ev.task_id]: { ...known, done: true } } }
      const all = Object.values(next.tasks)
      cue = name
        ? { text: `${name}完成啦（${all.filter(task => task.done).length}/${all.length}）`, motion: 'tilt' }
        : { text: '又完成一个任务啦～', motion: 'tilt' }
    } else if (status === 'failed') {
      cue = { text: `${name || '有个任务'}没做成，专家团会想办法补救` }
    } else if (status === 'incomplete') {
      cue = { text: `${name || '有个任务'}还差一点，等会儿再补` }
    }
  }

  if (next === run) return { state, cue }
  const merged = { ...state, [ev.run_id]: next }
  const ids = Object.keys(merged)
  // 插入顺序即先后顺序：只留最近几次运行
  for (const id of ids.slice(0, Math.max(0, ids.length - KEEP_RUNS))) delete merged[id]
  return { state: merged, cue }
}

/** 有运行正在规划或制作 */
export const petBusy = (state: PetState) => Object.values(state).some(run => run.status === 'planning' || run.status === 'running')

/**
 * 输入条里的一句话交给谁：
 * - steer：有任务在规划或制作（没有的话取排队中的），作为补充要求交给它；
 * - review：计划正等确认，后端不收补充要求，修改意见要写在计划卡片里；
 * - start：没有进行中的任务，在当前项目发起新任务。
 */
export type PetRoute = { kind: 'steer' | 'review'; runId: string } | { kind: 'start' }

export function petRoute(active: { id: string; status: string; conversation_id?: string; purpose?: string }[],
  chats: { active_id: string; default_id: string }): PetRoute {
  const current = active.filter(run => (run.conversation_id ?? chats.default_id) === chats.active_id && run.purpose !== 'verification')
  const find = (...statuses: string[]) => current.find(run => statuses.includes(run.status))
  const working = find('planning', 'running')
  if (working) return { kind: 'steer', runId: working.id }
  const review = find('awaiting_approval')
  if (review) return { kind: 'review', runId: review.id }
  const queued = find('queued')
  return queued ? { kind: 'steer', runId: queued.id } : { kind: 'start' }
}

export const PET_ASK = '想做什么事，直接跟我说'
/** 打开输入条时先说清楚话会交给谁：星灵跟着的是最近打开的项目，创作者此刻可能在别的页面 */
export const petTarget = (project: string | null) =>
  project ? `说吧，我转告「${short(project)}」的专家团～` : '还没打开项目，我把你的想法带回首页～'
export const PET_TOO_SHORT = '再多说一点嘛，我好转告专家团～'
export const PET_SENT: Record<PetRoute['kind'], string> = {
  steer: '收到，已经转告专家团啦～',
  start: '收到！专家团这就开工～',
  review: '计划还在等你确认，修改意见写在计划卡片里，我带你过去～',
}

export const PET_HELLO = '我在这儿陪你，有进展会告诉你～'
export const PET_CHAT = [
  '想到新点子了吗？点下面的笔告诉我～',
  '把我拖到不挡事的地方就好～',
  '试玩的时候记得多按几下，找找手感～',
  '月亮说，慢慢来也没关系 ✦',
  '卡住了就让专家团再改一轮～',
]
export const PET_BUSY_CHAT = [
  '专家团正在忙，我帮你盯着～',
  '别急别急，好游戏要慢慢磨～',
  '有进展我第一时间告诉你！',
]
