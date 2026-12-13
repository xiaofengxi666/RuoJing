import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  CheckCircle2,
  Clock,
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
import { api, errMsg } from '../../api'
import { ResourceLink } from '../shared/Resource'
import { useEvents, type Subscribe } from '../../events'
import { TERMINAL_RUN_STATUSES, TERMINAL_TASK_STATUSES, type BuildAction, type BuildResult, type FileNode, type Project } from '../../types'
import FileEditor from './FileEditor'
import type { SourceLocation } from '../canvas/RuntimeEntityTrace'
import BuildDiagnostics from './BuildDiagnostics'
import WechatDeviceReview from './WechatDeviceReview'
import { exportTargets, isLocalToolchain, verificationLabel } from '../../toolchains'

type Props = { project: Project; subscribe: Subscribe; onBuilt: () => void; onPlay: () => void; source?: SourceLocation }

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

export default function WorkspacePanel({ project, subscribe, onBuilt, onPlay, source }: Props) {
  const [tree, setTree] = useState<FileNode[]>([])
  const [treeError, setTreeError] = useState<string | null>(null)
  const [loadingTree, setLoadingTree] = useState(false)
  const [openDirs, setOpenDirs] = useState(() => {
    const parts = source?.file.split('/') ?? []
    return new Set(parts.slice(0, -1).map((_, index) => parts.slice(0, index + 1).join('/')))
  })
  const [selected, setSelected] = useState<string | null>(source?.file ?? null)

  const [building, setBuilding] = useState<BuildAction | null>(null)
  const [result, setResult] = useState<BuildResult | null>(null)
  const [buildError, setBuildError] = useState<string | null>(null)
  const [reviewVersion, setReviewVersion] = useState(0)
  const awaitingDevice = result?.error_code === 'DEVICE_REVIEW_REQUIRED'
  const targets = exportTargets(project.engine)
  const localToolchain = isLocalToolchain(project.engine)
  const actions = [...(localToolchain ? [
    { id: 'detect' as const, label: '检测环境', icon: RefreshCw },
    { id: 'open' as const, label: '打开开发工具', icon: ExternalLink },
  ] : []), ...BUILD_ACTIONS]
  const [exportTarget, setExportTarget] = useState(targets[0]?.[0] ?? 'web')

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
    if (project.engine === 'wechat' && ['wechat.preview.updated', 'connection.restored', 'file.updated', 'project.version'].includes(ev.type)) {
      setReviewVersion(n => n + 1)
    }
    if (ev.type === 'connection.restored' || ev.type === 'file.updated') loadTree()
    if ((ev.type === 'task.status' && TERMINAL_TASK_STATUSES.includes(ev.data.status))
      || (ev.type === 'run.status' && TERMINAL_RUN_STATUSES.includes(ev.data.status))) loadTree()
  })

  const dslPaths = useMemo(() => {
    const out: string[] = []
    const walk = (nodes: FileNode[]) => nodes.forEach(n => {
      if (n.type === 'file' && (n.path.endsWith('.rj') || n.path.endsWith('.rj.ts'))) out.push(n.path)
      if (n.children) walk(n.children)
    })
    walk(tree)
    return out
  }, [tree])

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
      setResult(await api.build(project.id, action, action === 'export' && targets.length ? exportTarget : undefined))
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
            onClick={() => setSelected(n.path)}
            title={`${n.path} ${fmtSize(n.size)}`}
          >
            <span style={{ width: 13 }} />
            <FileText size={14} className="muted" />
            <span className="ellipsis">{n.name}</span>
          </button>
        )
      })


  return (
    <div className="workspace-panel">
      <div className="panel-toolbar">
        {targets.length > 0 && (
          <select aria-label="导出平台" value={exportTarget} disabled={building !== null} onChange={event => setExportTarget(event.target.value)}>
            {targets.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
          </select>
        )}
        {actions.map(({ id, label, icon: Icon }) => id === 'run' && project.engine === 'unreal' ? (
          <button key={id} className="secondary pill-button" disabled={building !== null} onClick={onPlay}>
            <Play size={14} /> 本机试玩
          </button>
        ) : (
          <button key={id} className="secondary pill-button" disabled={building !== null} onClick={() => build(id)}>
            {building === id ? <LoaderCircle size={14} className="spin" /> : <Icon size={14} />} {building === id ? `${label}中…` : label}
          </button>
        ))}
        <span className="toolbar-hint">{localToolchain ? '检测本机工具 · 编译与设备运行 · 下载工程或平台产物' : project.engine === 'unreal' ? '校验工程 · 在本机试玩 Windows 游戏 · 导出游戏包' : project.engine === 'aot' ? '双端校验与运行验证 · 选择平台导出 · 下载后独立试玩' : '校验语法 · 无头运行冒烟测试 · 下载导出产物'}</span>
        <span className="grow" />
        <button className="text-button" onClick={loadTree} disabled={loadingTree}>
          <RefreshCw size={13} className={loadingTree ? 'spin' : ''} /> 刷新文件
        </button>
      </div>

      {(result || buildError) && (
        <div className={'build-result ' + (awaitingDevice ? 'pending' : result?.ok ? 'ok' : 'bad')}>
          <div className="build-result-head">
            {awaitingDevice ? <Clock size={15} /> : result?.ok ? <CheckCircle2 size={15} /> : <XCircle size={15} />}
            <span>
              {awaitingDevice ? '等待真机验收' : result ? `${actions.find((a) => a.id === result.action)?.label ?? result.action}${result.ok ? '成功' : '失败'}` : '构建请求失败'}
              {!awaitingDevice && result?.details?.verification && ` · ${verificationLabel(result.details.verification)}`}
              {result?.target && ` · ${result.target === 'all' ? 'Web + Windows' : result.target}`}
            </span>
            {result?.url && (
              <ResourceLink className="secondary small" href={result.url} target="_blank" rel="noreferrer">
                <ExternalLink size={12} /> {project.engine === 'aot' ? '打开 Web 试玩' : '打开'}
              </ResourceLink>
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
                  <ResourceLink className="text-button" download href={`/api/projects/${encodeURIComponent(project.id)}/artifact?path=${encodeURIComponent(a)}`}>下载产物</ResourceLink>
                </li>
              ))}
            </ul>
          )}
          <BuildDiagnostics diagnostics={result?.diagnostics} onOpenFile={setSelected} assetImport={result?.details?.asset_import} />
          {result?.log && <pre className="code-block build-log">{result.log}</pre>}
        </div>
      )}

      {project.engine === 'wechat' && <WechatDeviceReview key={project.id} pid={project.id} refresh={reviewVersion} result={result} />}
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
            <FileEditor key={selected} projectId={project.id} path={selected} dslPaths={dslPaths}
              position={source?.file === selected ? source : undefined} onSaved={() => { loadTree(); onBuilt() }}/>
          ) : (
            <div className="panel-empty">
              <Code2 size={30} />
              <p>
                从左侧选择文件
                <br />
                查看与编辑专家团写下的代码
              </p>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
