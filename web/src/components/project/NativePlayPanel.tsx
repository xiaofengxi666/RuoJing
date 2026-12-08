import { useEffect, useState } from 'react'
import { Code2, Gamepad2, LoaderCircle, Play, RotateCw } from 'lucide-react'
import { api, errMsg } from '../../api'
import type { NativePlayStatus, Project } from '../../types'

type Props = {
  project: Project
  active: boolean
  onRefresh: () => void
  onOpenWorkspace: () => void
}

export default function NativePlayPanel({ project, active, onRefresh, onOpenWorkspace }: Props) {
  const [status, setStatus] = useState<NativePlayStatus | null>(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [checking, setChecking] = useState(true)
  const [launching, setLaunching] = useState(false)
  const [refresh, setRefresh] = useState(0)

  useEffect(() => {
    let current = true
    setChecking(true)
    setError('')
    setNotice('')
    void api.nativePlayStatus(project.id).then(result => {
      if (current) setStatus(result)
    }).catch(e => {
      if (current) { setStatus(null); setError(errMsg(e)) }
    }).finally(() => {
      if (current) setChecking(false)
    })
    return () => { current = false }
  }, [project.id, project.updated_at, active, refresh])

  async function launch() {
    setLaunching(true)
    setError('')
    setNotice('')
    try {
      const result = await api.launchNativePlay(project.id)
      setNotice(result.already_running ? '游戏已在运行，请切换到游戏窗口。' : '已启动游戏，请切换到游戏窗口。')
    } catch (e) {
      setError(errMsg(e))
    } finally {
      setLaunching(false)
    }
  }

  let description = status?.reason
  if (status?.available) description = active
    ? '项目正在制作中，完成后可启动已有的 Windows 游戏包。'
    : '游戏将在运行若境的 Windows 电脑上打开独立窗口。'

  return (
    <section className="viewport" aria-label="Windows 本机试玩">
      <div className="empty-viewport">
        <div className="orbital" aria-hidden="true"><Gamepad2 size={34} strokeWidth={1.6} /></div>
        <h2>{project.name} · Windows 试玩</h2>
        <p role="status">{checking ? '正在检查 Windows 游戏包…' : notice || description}</p>
        {error && <p className="job-error" role="alert">{error}</p>}
        <div className="empty-actions">
          {status?.available && <button className="primary" type="button" disabled={active || checking || launching} onClick={launch}>
            {launching ? <LoaderCircle size={14} className="spin" /> : <Play size={14} />} {launching ? '正在启动…' : '启动游戏'}
          </button>}
          {status && !status.available && !checking && <button className="primary" type="button" onClick={onOpenWorkspace}>
            <Code2 size={14} /> 打开工程页
          </button>}
          <button className="secondary" type="button" disabled={checking || launching} onClick={() => { setRefresh(n => n + 1); onRefresh() }}>
            <RotateCw size={14} /> 重新检查
          </button>
        </div>
      </div>
    </section>
  )
}
