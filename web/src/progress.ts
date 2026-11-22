import type { Project, RunSummary } from './types.ts'

export const STEPS = ['描述需求', '制作人规划', '专家制作', 'QA 验收', '试玩发布']
export const AGENT_STEPS = ['描述需求', '读取工程', '智能体制作', '自行检查', '查看成果']

export type Progress = { title: string; desc: string; tone: 'idle' | 'busy' | 'done' | 'warn' | 'bad'; done: number; current: number }

export function taskProgress(tasks: RunSummary['tasks']) {
  const currentTasks = tasks.filter(task => !task.superseded)
  return { currentTasks, done: currentTasks.filter(task => task.status === 'completed').length, total: currentTasks.length }
}

/** 把一次运行映射到五步制作流程（专家团页右侧制作面板）。 */
export function progressOf(run: RunSummary | null, project: Project): Progress {
  if (!run) {
    return { title: '等待你的游戏创意', desc: '在输入框描述玩法与风格', tone: 'idle', done: 0, current: 0 }
  }
  const { currentTasks, done: finished, total } = taskProgress(run.tasks)
  const running = currentTasks.filter((t) => t.status === 'running')
  const qaBusy = running.some((t) => t.role === 'qa')
  switch (run.status) {
    case 'queued':
      return { title: '任务已排队，等待开始', desc: '同一项目按顺序制作，开始后会自动更新进度。', tone: 'busy', done: 1, current: 1 }
    case 'planning':
      return { title: '制作人正在拆解需求、规划任务', desc: run.prompt, tone: 'busy', done: 1, current: 1 }
    case 'awaiting_approval':
      return { title: '计划已拟好，等待你确认', desc: run.plan_proposal?.summary || run.prompt, tone: 'warn', done: 1, current: 1 }
    case 'running':
      return {
        title: `${run.mode === 'agent' ? '智能体制作中' : '专家团制作中'} · ${finished} / ${total} 个任务完成`,
        desc: running.length ? `正在进行：${running.map((t) => t.title).join('、')}` : run.plan_summary || run.prompt,
        tone: 'busy',
        done: qaBusy ? 3 : 2,
        current: qaBusy ? 3 : 2,
      }
    case 'completed':
      if (run.mode === 'agent') return { title: '本轮制作完成', desc: run.summary || '智能体已完成本轮任务，请查看成果和自测记录。', tone: 'done', done: 5, current: 5 }
      if (run.acceptance && run.acceptance.scope !== 'game') {
        return { title: '本轮制作完成', desc: run.summary || '本次修改已按清单验收，可查看成果与未验证项。', tone: 'done', done: 5, current: 5 }
      }
      return project.preview_url
        ? { title: '制作完成，可以试玩了', desc: run.summary || '最新版本已生成预览，打开试玩页体验。', tone: 'done', done: 5, current: 5 }
        : { title: '制作完成', desc: run.summary || (project.engine === 'unreal' ? '打开试玩页检查 Windows 游戏包，打包后即可在本机启动。' : '可在工程页运行或导出 Web 版本，生成试玩预览。'), tone: 'done', done: 4, current: 4 }
    case 'incomplete': {
      const unfinishedWork = currentTasks.some((t) => t.role !== 'qa' && t.status !== 'completed')
      return {
        title: '本次制作未完成',
        desc: run.error || '仍有任务或验收未通过，请查看制作记录后继续完善。',
        tone: 'warn',
        done: unfinishedWork ? 2 : 3,
        current: unfinishedWork ? 2 : 3,
      }
    }
    case 'failed':
      return { title: '本次运行失败', desc: run.error || '查看制作记录了解失败原因，修改需求后重新开始。', tone: 'bad', done: 1, current: 2 }
    case 'interrupted':
      return { title: '本次运行等待恢复', desc: run.error || '核对未确认的调用后，从中断处继续。', tone: 'warn', done: 1, current: 2 }
    case 'cancelled':
      return { title: '本次运行已取消', desc: '已完成的任务产出会保留，可以继续给专家团布置任务。', tone: 'bad', done: 1, current: 2 }
  }
}

/** 项目标题旁的状态：以最近一次运行为准，没有进行中的运行时看是否已有试玩页。 */
export function projectStatus(latest: RunSummary | null, project: Project): { label: string; tone: '' | 'good' | 'busy' | 'warn' } {
  switch (latest?.status) {
    case 'queued':
      return { label: '排队中', tone: 'busy' }
    case 'planning':
      return { label: '规划中', tone: 'busy' }
    case 'awaiting_approval':
      return { label: '待确认计划', tone: 'warn' }
    case 'running': {
      const { done, total } = taskProgress(latest.tasks)
      return { label: total ? `制作中 ${done}/${total}` : '制作中', tone: 'busy' }
    }
    case 'interrupted':
      return { label: '待恢复', tone: 'warn' }
    case 'incomplete':
      return { label: '未完成', tone: 'warn' }
    case 'completed':
      if (project.engine === 'unreal' && !project.preview_url) return { label: '制作完成', tone: 'good' }
      break
  }
  return project.preview_url ? { label: '可试玩', tone: 'good' } : { label: latest ? '待继续' : '待开始', tone: '' }
}
