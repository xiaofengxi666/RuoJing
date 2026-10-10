import { useCallback, useEffect, useState } from 'react'
import {
  CheckCircle2,
  ChevronDown,
  Code2,
  ChevronRight,
  ExternalLink,
  FileText,
  Folder,
  FolderOpen,
  LoaderCircle,
  Package,
  Play,
  RefreshCw,
  ShieldCheck,
  X,
  XCircle,
} from 'lucide-react'
import { api, coreUrl, errMsg } from '../api'
import { useEvents, type Subscribe } from '../events'
import { TERMINAL_TASK_STATUSES, type BuildAction, type BuildResult, type FileNode, type Project } from '../types'

type Props = { project: Project; subscribe: Subscribe; onBuilt: () => void }

const BUILD_ACTIONS: { id: BuildAction; label: string; icon: typeof Play }[] = [
  { id: 'validate', label: '校验', icon: ShieldCheck },
  { id: 'run', label: '运行', icon: Play },
  { id: 'export', label: '导出', icon: Package },
]

function fmtSize(n?: number) {
  if (n === undefined) return ''
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`
  return `${(n / 1024 / 1024).toFixed(1)} MB`
}

export default function WorkspacePanel({ project, subscribe, onBuilt }: Props) {
  const [tree, setTree] = useState<FileNode[]>([])
  const [treeError, setTreeError] = useState<string | null>(null)
  const [loadingTree, setLoadingTree] = useState(false)
  const [openDirs, setOpenDirs] = useState<Set<string>>(new Set())
  const [selected, setSelected] = useState<string | null>(null)
  const [content, setContent] = useState<string | null>(null)
  const [fileError, setFileError] = useState<string | null>(null)

  const [building, setBuilding] = useState<BuildAction | null>(null)
  const [result, setResult] = useState<BuildResult | null>(null)
  const [buildError, setBuildError] = useState<string | null>(null)

  const loadTree = useCallback(async () => {
    setLoadingTree(true)
    try {
      setTree(await api.files(project.id))
      setTreeError(null)
    } catch (e) {
      setTreeError(errMsg(e))
    } finally {
      setLoadingTree(false)
    }
  }, [project.id])

  useEffect(() => {
    loadTree()
  }, [loadTree])

  // Agents write files during runs; refresh when a task or run finishes.
  useEvents(subscribe, (ev) => {
    if ((ev.type === 'task.status' || ev.type === 'run.status') && TERMINAL_TASK_STATUSES.includes(ev.data.status)) loadTree()
  })

  const openFile = async (path: string) => {
    setSelected(path)
    setContent(null)
    setFileError(null)
    try {
      const r = await api.file(project.id, path)
      setContent(r.content)
    } catch (e) {
      setFileError(errMsg(e))
    }
  }

  const toggleDir = (path: string) =>
    setOpenDirs((s) => {
      const n = new Set(s)
      if (n.has(path)) n.delete(path)
      else n.add(path)
      return n
    })

  const build = async (action: BuildAction) => {
    setBuilding(action)
    setBuildError(null)
    setResult(null)
    try {
      setResult(await api.build(project.id, action))
      onBuilt()
      loadTree()
    } catch (e) {
      setBuildError(errMsg(e))
    } finally {
      setBuilding(null)
    }
  }

  const renderNodes = (nodes: FileNode[], depth: number) =>
    [...nodes]
      .sort((a, b) => (a.type === b.type ? a.name.localeCompare(b.name) : a.type === 'dir' ? -1 : 1))
      .map((n) => {
        const pad = { paddingLeft: 8 + depth * 14 }
        if (n.type === 'dir') {
          const open = openDirs.has(n.path)
          return (
            <div key={n.path}>
              <button className="tree-row" style={pad} onClick={() => toggleDir(n.path)}>
                {open ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
                {open ? <FolderOpen size={14} className="dir-icon" /> : <Folder size={14} className="dir-icon" />}
                <span className="ellipsis">{n.name}</span>
              </button>
              {open && n.children && renderNodes(n.children, depth + 1)}
            </div>
          )
        }
        return (
          <button
            key={n.path}
            className={'tree-row' + (selected === n.path ? ' active' : '')}
            style={pad}
            onClick={() => openFile(n.path)}
            title={`${n.path} ${fmtSize(n.size)}`}
          >
            <span style={{ width: 13 }} />
            <FileText size={14} className="muted" />
            <span className="ellipsis">{n.name}</span>
          </button>
        )
      })

  const lines = content?.split('\n') ?? []
  const openPath = window.ruojing?.openPath

  return (
    <div className="workspace-panel">
      <div className="panel-toolbar">
        {BUILD_ACTIONS.map(({ id, label, icon: Icon }) => (
          <button key={id} className="secondary pill-button" disabled={building !== null} onClick={() => build(id)}>
            {building === id ? <LoaderCircle size={14} className="spin" /> : <Icon size={14} />} {building === id ? `${label}中…` : label}
          </button>
        ))}
        <span className="toolbar-hint">校验语法 · 无头运行冒烟测试 · 导出 Web 版本</span>
        <span className="grow" />
        <button className="text-button" onClick={loadTree} disabled={loadingTree}>
          <RefreshCw size={13} className={loadingTree ? 'spin' : ''} /> 刷新文件
        </button>
      </div>

      {(result || buildError) && (
        <div className={'build-result ' + (result?.ok ? 'ok' : 'bad')}>
          <div className="build-result-head">
            {result?.ok ? <CheckCircle2 size={15} /> : <XCircle size={15} />}
            <span>
              {result ? `${BUILD_ACTIONS.find((a) => a.id === result.action)?.label ?? result.action}${result.ok ? '成功' : '失败'}` : '构建请求失败'}
            </span>
            {result?.url && (
              <a className="secondary small" href={coreUrl(result.url)} target="_blank" rel="noreferrer">
                <ExternalLink size={12} /> 打开
              </a>
            )}
            <span className="grow" />
            <button className="icon-button" aria-label="关闭构建结果" onClick={() => (setResult(null), setBuildError(null))}>
              <X size={15} />
            </button>
          </div>
          {buildError && <p className="job-error">{buildError}</p>}
          {result && result.artifacts.length > 0 && (
            <ul className="artifact-list">
              {result.artifacts.map((a) => (
                <li key={a}>
                  {a}
                  {openPath && (
                    <button className="text-button" onClick={() => openPath(a)}>
                      打开
                    </button>
                  )}
                </li>
              ))}
            </ul>
          )}
          {result?.log && <pre className="code-block build-log">{result.log}</pre>}
        </div>
      )}

      <div className="workspace-body">
        <div className="file-tree">
          <div className="panel-head">
            <Folder size={14} />
            工程文件
          </div>
          <div className="file-tree-scroll">
            {treeError && <p className="job-error">{treeError}</p>}
            {!treeError && tree.length === 0 && (
              <p className="side-empty">{loadingTree ? '加载中…' : '工程目录为空，专家团开始制作后会写入文件'}</p>
            )}
            {renderNodes(tree, 0)}
          </div>
        </div>
        <div className="code-viewer">
          {selected ? (
            <>
              <div className="panel-head">
                <FileText size={14} />
                <span className="ellipsis">{selected}</span>
                <span className="grow" />
                <small>只读 · {lines.length} 行</small>
              </div>
              {fileError ? (
                <p className="job-error pad">{fileError}</p>
              ) : content === null ? (
                <p className="side-empty">加载中…</p>
              ) : (
                <div className="code-scroll">
                  <table className="code-table">
                    <tbody>
                      {lines.map((l, i) => (
                        <tr key={i}>
                          <td className="ln">{i + 1}</td>
                          <td className="lc">{l || ' '}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </>
          ) : (
            <div className="panel-empty">
              <Code2 size={30} />
              <p>
                从左侧选择文件
                <br />
                查看专家团写下的代码
              </p>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
