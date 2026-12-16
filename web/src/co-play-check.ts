import { hasGameState, orderedPaths, readSample, stageSize } from './parallel-play.ts'
import { checkpoint, replicated, type Checkpoint } from './timeline.ts'
import { loadFrame, previewCommand } from './preview-command.ts'

type LiveCheck = { state?: unknown; loaded?: boolean; setter?: boolean; pause?: string; before?: unknown; after?: unknown }
type Check = { status: 'observed' | 'declared' | 'missing' | 'uncertain'; detail: string; retryOnly?: boolean }
type Topic = 'state' | 'tuning' | 'pause' | 'rules' | 'replay'
export type StudioChecks = Record<Topic, Check>
export const topics: Record<Topic, string> = {
  state: '状态读取', tuning: '参数调节', pause: '暂停与继续', rules: '规则推演', replay: '同种子回放',
}

function stable(left: unknown, right: unknown) {
  const a = readSample({ state: left }).fields, b = readSample({ state: right }).fields
  if (!hasGameState(a) || !hasGameState(b)) return undefined
  return orderedPaths([a, b]).every(key => a[key] === b[key])
}

function replayMatches(first: Checkpoint, second: Checkpoint) {
  // The timeline can also compare plain screen text. For the startup
  // diagnostic only credit actual state, including the opening and end.
  if ([first, second].some(copy => copy.at !== 250 || copy.samples[0]?.at !== 0 ||
    copy.samples.at(-1)?.at !== 250 || copy.samples.some(sample => !hasGameState(sample.fields)))) return
  return replicated(first, second)
}

export function studioChecks(live: LiveCheck | undefined, count: number, copies: Checkpoint[]): StudioChecks {
  const fields = readSample({ state: live?.state }).fields
  const still = stable(live?.before, live?.after)
  const failed: Check = { status: 'uncertain', retryOnly: true, detail: '未取得副本响应，请检查入口或稍后重试。' }
  const rules = copies[0]?.editable ?? []
  const match = copies.length === 2 ? replayMatches(copies[0], copies[1]) : undefined
  const consistentRules = copies.length === 2 && JSON.stringify(rules) === JSON.stringify(copies[1].editable)
  return {
    state: !live ? failed : hasGameState(fields) ? { status: 'observed', detail: '启动时读到 ' + Object.keys(fields).length + ' 个可比较字段。' }
      : { status: 'missing', detail: '启动时没有读到可比较的状态。' },
    tuning: !live ? failed : !count ? { status: 'missing', detail: '缺少有效的 tuning.json 参数表。' }
      : live.loaded !== true ? { status: 'uncertain', detail: '有参数表，未观察到游戏加载它。' }
      : live.setter !== true ? { status: 'missing', detail: '已加载参数表，缺少实时调参接口。' }
      : { status: 'declared', detail: '加载了 ' + count + ' 项参数，提供调参接口。实际影响请在平行宇宙对照。' },
    pause: !live ? failed : live.pause === 'missing' ? { status: 'missing', detail: '游戏没有提供暂停回调。' }
      : live.pause !== 'resumed' ? { status: 'uncertain', detail: '暂停或恢复调用未成功。' }
      : still === false ? { status: 'uncertain', detail: '暂停期间观测到状态变化。' }
      : still === undefined ? { status: 'declared', detail: '已调用暂停与恢复，缺少可核对的状态。' }
      : { status: 'observed', detail: '已调用暂停和恢复。暂停 180 毫秒内两次状态读数一致。' },
    rules: copies.length !== 2 ? failed : !consistentRules ? { status: 'uncertain', detail: '两次规则声明未能核对。' }
      : rules.length ? { status: 'declared', detail: '找到 ' + rules.length + ' 项条件判定。录制操作后可查看触发与结果。' }
      : { status: 'missing', detail: '启动时未发现可编辑的条件判定。' },
    replay: copies.length !== 2 ? failed : match ? { status: 'observed', detail: '两次从头运行，前 250 毫秒的状态采样一致。' }
      : { status: 'uncertain', detail: match === false ? '两次启动的状态或判定不同。' : '缺少可比状态，无法核对回放。' },
  }
}

export function studioDraft(checks: StudioChecks, revision: string) {
  const needs = (key: Topic) => !checks[key].retryOnly && ['missing', 'uncertain'].includes(checks[key].status)
  const tasks = [
    needs('state') && '用 window.__ruojingInspect() 同步返回 phase 和玩家可见的进度、得分等实际状态，保持只读。',
    needs('tuning') && '让入口真正加载 tuning.json 的至少四项参数，优先接入能改变策略或节奏的数值。用 window.__ruojingSetTuning(id,value) 只确认实际应用的值。',
    needs('pause') && '核对编辑暂停。新版 bootstrapGame 在编辑预览中支持标准计时器。使用自定义时钟或旧运行库时，实现 window.__ruojingPauseForEdit()，暂停输入和计时并返回恢复函数，避免恢复后时间跳跃。',
    needs('rules') && '先找一个已存在的成败或收益判断。新版 bootstrapGame 的 init({rule}) 里声明，例如 const safe=rule("safe","落点安全",["落在实地","有体力"])，原判断处用 safe(onGround,energy>0)。按本作实际规则替换，只接入等价的全满足条件。旧项目可用 __ruojingPredicates 和 __ruojingResolveRule，保留原有 __ruojingRules。没有适用条件就说明原因。',
    needs('replay') && '检查随机数、加载完成标志和计时。用 Math.random()、performance.now()、requestAnimationFrame 支持固定种子重放。核对同一输入的两次结果。',
  ].filter(Boolean)
  return tasks.length ? [
    '请检查 Web 游戏的共创接入，检测版本 ' + revision + '。先核对当前代码，保留已有接入、正常玩法和发布行为。',
    ...tasks, '用真实操作复验原路线、另一种结果和重开，保留已有体验锁。请分别报告已验证的行为和仍待验证项。',
  ].join('\n') : ''
}

// Use a single hidden frame at a time. Each load starts at the same
// version and seed. Never persist game-provided data or send it to a model.
export async function checkStudioFrame(frame: HTMLIFrameElement, src: string, count: number, signal: AbortSignal,
  onProgress: (message: string) => void) {
  const url = new URL(src)
  if (url.origin === location.origin) throw Error('需要独立的游戏预览地址。')
  url.searchParams.set('__ruojing_coplay', '123')
  frame.width = String(stageSize.width)
  frame.height = String(stageSize.height)
  let live: LiveCheck | undefined
  const copies: Checkpoint[] = []
  try {
    onProgress('正在检查状态、调参和暂停…')
    await loadFrame(frame, url.href, signal)
    live = await previewCommand<LiveCheck>(frame, { action: 'checkStudio' }, signal, 8500)
  } catch { signal.throwIfAborted() }
  url.searchParams.set('__ruojing_timeline', '1')
  for (let i = 0; i < 2; i++) {
    try {
      onProgress('正在核对同种子回放 · ' + (i + 1) + ' / 2')
      url.searchParams.set('__ruojing_take', String(i))
      await loadFrame(frame, url.href, signal)
      const raw = await previewCommand<Parameters<typeof checkpoint>[0]>(frame, {
        action: 'seek', context: crypto.randomUUID(), at: 250, events: [], marks: [250],
      }, signal, 8500)
      copies.push(checkpoint(raw, 250))
    } catch { signal.throwIfAborted(); break }
  }
  return studioChecks(live, count, copies)
}
