import { useEffect, useMemo, useRef, useState } from 'react'
import { Clapperboard, Download, Pause, Play, RotateCcw, Video } from 'lucide-react'
import { errMsg, saveDownload } from '../../api'
import { studioApi } from '../../studio-api'
import { chapterNames, editFilm, fileTitle, offlineFilm, reusedShots, sceneAt, timecode, timing, type Film } from '../../film'
import { recordFilm, webmType } from '../../film-video'
import type { StudioProps } from './StudioDialog'
import { useStudioDraft } from './useStudioDraft'
import './documentary.css'

function Player({ film, time, running, disabled, onSeek, onToggle }: {
  film: Film; time: number; running: boolean; disabled: boolean; onSeek: (seconds: number) => void; onToggle: () => void
}) {
  const { index, scene, frames, total } = sceneAt(film, time)
  const { starts } = timing(film)
  return <>
    <div className="documentary-player">
      <div className="studio-row"><b>{String(index + 1).padStart(2, '0')}　{chapterNames[scene.kind]}</b><small>{scene.source}</small></div>
      <div className="film-screen" data-kind={scene.kind}>
        {frames.length ? frames.map((data, i) => <figure key={i}>
          <img alt={scene.title} src={'data:image/jpeg;base64,' + data}/>
          {scene.comparison && <figcaption>{i ? '实验版' : '对照版'}</figcaption>}
        </figure>) : <div><small>若 境　/　游 戏 制 作 记 录</small><strong>{scene.title}</strong></div>}
      </div>
      <div className="film-caption">{!!frames.length && <h3>{scene.title}</h3>}<p>{scene.caption}</p></div>
      <div className="studio-row film-controls">
        <button type="button" onClick={onToggle} disabled={disabled} className="film-play" aria-label={running ? '暂停' : '播放'}>
          {running ? <Pause size={16}/> : time >= total ? <RotateCcw size={16}/> : <Play size={16}/>}
        </button>
        <input type="range" aria-label="纪录片播放位置" min={0} max={total} step={.05} value={Math.min(total, time)}
          disabled={disabled} onChange={e => onSeek(+e.target.value)}/>
        <span>{timecode(time)} / {timecode(total)}</span>
      </div>
    </div>
    <div className="film-chapters">{film.chapters.map((c, i) => <button key={i} aria-current={index === i} data-chapter={c.kind}
      disabled={disabled} onClick={() => onSeek(starts[i])}><b>{chapterNames[c.kind]}</b><small>{timecode(starts[i])}</small></button>)}</div>
  </>
}

export default function DocumentaryStudio({ project, revision, disabled, onBusy, onAskFix }: StudioProps) {
  const [options, setOptions] = useStudioDraft('options', { include_feedback: false, include_prompt: false, include_experiments: true, capture_game: true })
  const [source, setSource] = useStudioDraft<Film | undefined>('source', undefined)
  const [omitted, setOmitted] = useStudioDraft<number[]>('omitted', [])
  const [captions, setCaptions] = useStudioDraft<Record<number, string>>('captions', {})
  const [cursor, setCursor] = useState(0)
  const [playing, setPlaying] = useState(false)
  const [job, setJob] = useState<'generate' | 'record'>()
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const [settings, setSettings] = useStudioDraft('settings', true)
  const task = useRef<AbortController | null>(null)
  const start = useRef(0)
  const film = useMemo(() => source && editFilm(source, omitted, captions), [source, omitted, captions])
  const shared = useMemo(() => source ? reusedShots(source, omitted) : [], [source, omitted])
  const total = film ? timing(film).total : 0
  const edited = !!omitted.length || !!Object.keys(captions).length
  const recording = job === 'record'

  useEffect(() => () => task.current?.abort(), [])
  useEffect(() => {
    if (!playing) return
    let raf = 0
    function tick() {
      const point = (performance.now() - start.current) / 1000
      setCursor(Math.min(total, point))
      if (point >= total) setPlaying(false)
      else raf = requestAnimationFrame(tick)
    }
    tick()
    return () => cancelAnimationFrame(raf)
  }, [playing, total])

  const seek = (seconds: number) => {
    start.current = performance.now() - seconds * 1000
    setCursor(seconds)
  }
  const toggle = () => {
    if (!playing) seek(cursor >= total ? 0 : cursor)
    setPlaying(!playing)
  }
  function reset() {
    setPlaying(false); setCursor(0); setMessage('')
  }
  async function perform(which: 'generate' | 'record') {
    if (disabled || task.current) return
    const controller = new AbortController()
    task.current = controller
    reset(); setJob(which); onBusy(true); setError('')
    try {
      if (which === 'generate') {
        const data = await studioApi.documentary(project.id, { expected_revision: revision, ...options }, controller.signal)
        if (controller.signal.aborted) return
        setSource(data); setSettings(false); setOmitted([]); setCaptions({})
      } else if (film) {
        const blob = await recordFilm(film, setCursor, controller.signal)
        if (controller.signal.aborted) return
        saveDownload(blob, fileTitle(film) + '.webm')
        setMessage('WebM 已生成，大小 ' + (blob.size / 1048576).toFixed(1) + ' MB。')
      }
    } catch (reason) {
      if (controller.signal.aborted) setMessage('已取消。')
      else setError(errMsg(reason))
    } finally {
      task.current = null
      setJob(undefined); onBusy(false)
    }
  }
  const config = <>
    <h3>选择素材</h3>
    <fieldset disabled={disabled}>
      {([
        ['capture_game', '在本机重建最早的网页快照，录制当前游戏'],
        ['include_experiments', '本项目的设计经验和对照截图'],
        ['include_prompt', '最早留存的制作请求'],
        ['include_feedback', '最近确认的真人反馈摘录'],
      ] as const).map(([key, title]) => <label className="studio-check" key={key}>
        <input type="checkbox" checked={options[key]} onChange={e => setOptions({ ...options, [key]: e.target.checked })}/>{title}</label>)}
      <small>默认使用项目描述、历史检查、版本记录和可核对的试玩画面。勾选的请求与反馈可能含私人文字，请在分享前检查字幕和截图。</small>
      <button className="primary generate-film" onClick={() => void perform('generate')}><Clapperboard size={16}/>{film ? '重新生成并重置剪辑' : '生成纪录片与诊断'}</button>
      {film && <button className="text-button" onClick={() => setSettings(false)}>返回已有剪辑</button>}
    </fieldset>
  </>
  return <div className="studio-grid documentary-studio">
    <section>
      {film ? <Player film={film} running={playing} time={cursor} disabled={disabled} onSeek={seek} onToggle={toggle}/>
        : <div className="film-intro studio-stack"><Clapperboard size={40}/><small>RUOJING　/　制作手记</small>
          <h3>{project.name}</h3>
          <p>从创意、最早的原型，到关键失败和修改对照，自动编排带来源的章节。短路线会在独立浏览器副本中复跑。</p>
          <p>没有素材的章节会略过或使用版本文字卡。录制画面会抽帧，复盘结果仅供设计参考。</p>
        </div>}
      {job && <div className="studio-row">
        <p role="status">{recording ? '正在录制静音字幕视频，请保持此窗口在前台…' : '正在核对材料并生成影片…'}</p>
        <button className="secondary" onClick={() => task.current?.abort()}>取消{recording ? '录制' : '生成'}</button>
      </div>}
      {film && !settings && <>
        <div className="studio-actions">
          <button className="secondary film-html" disabled={disabled} onClick={() => {
            saveDownload(new Blob([offlineFilm(film)], { type: 'text/html;charset=utf-8' }), fileTitle(film) + '.html')
            setMessage('已生成离线播放器' + (film.diagnostics.length ? '和诊断报告。' : '。'))
          }}><Download size={15}/> 离线 HTML{film.diagnostics.length ? ' 与报告' : ''}</button>
          <button className="primary film-video" disabled={disabled || !webmType()} onClick={() => void perform('record')}><Video size={15}/> 导出 WebM</button>
          <button className="text-button" disabled={disabled} onClick={() => { setSettings(true); setPlaying(false) }}>重新选材</button>
        </div>
        <small>{webmType() ? '视频为 720p 静音字幕版，录制耗时约 ' + total + ' 秒。' : '当前浏览器不支持 WebM 录制。'}
          画面已抽帧，播放时间与原始游戏时序不同。</small>
      </>}
      {message && <p role="status">{message}</p>}
      {error && <p role="alert">{error}</p>}
    </section>
    <section>
      {settings || !film || !source ? config : <>
        <h3>制作手记 <small>{film.chapters.length} 幕 · {source.versions} 份版本记录</small></h3>
        <details className="edit-film">
          <summary>选择章节与编辑字幕</summary>
          <small>每幕可单独去掉。失败现场与版本对照可能使用相同画面，请逐幕检查标题、来源和截图。</small>
          <fieldset disabled={disabled}>
            {source.chapters.map((c, i) => <div key={i}>
              <label className="studio-check"><input type="checkbox" checked={!omitted.includes(i)}
                disabled={film.chapters.length === 1 && !omitted.includes(i)}
                onChange={e => { reset(); setOmitted(e.target.checked ? omitted.filter(j => j !== i) : [...omitted, i]) }}/>
                {i + 1}. {chapterNames[c.kind]} · {c.title}</label>
              {!omitted.includes(i) && <textarea aria-label={'第 ' + (i + 1) + ' 幕字幕'} rows={3} value={captions[i] ?? c.caption}
                maxLength={130} onChange={e => { reset(); setCaptions({ ...captions, [i]: e.target.value }) }}/>}
            </div>)}
            <button className="text-button" onClick={() => { reset(); setOmitted([]); setCaptions({}) }}>恢复自动剪辑</button>
          </fieldset>
        </details>
        {shared.length > 0 && <div className="film-finding reused-shots" role="status">
          <b>第 {shared.map(i => i + 1).join('、')} 幕仍含已去掉的画面</b>
          <p>序号对应剪辑列表。导出时这些镜头仍会出现。</p>
          {shared.length < film.chapters.length && <button className="secondary" disabled={disabled}
            onClick={() => { reset(); setOmitted([...omitted, ...shared]) }}>一并去掉这些章节</button>}
        </div>}
        {edited && <small>导出仅保留选中章节，清空的字幕保持为空。为避免带回删去的文字，剪辑后不附原诊断。</small>}
        <h4>诊断与复验建议</h4>
        {source.diagnostics.map((d, i) => <article className="film-finding" key={i}>
          <b>{d.title}</b><p>{d.detail}</p><small>{d.next_step}</small>
        </article>)}
        {!!film.warnings.length && <details open><summary>素材说明</summary>
          {film.warnings.map((w, i) => <p key={i}>{w}</p>)}
        </details>}
        <button className="text-button" disabled={disabled} onClick={() => onAskFix(
          '请核实以下制作复盘中的问题，区分旧版记录和当前表现，再安排复测。\n' +
          source.diagnostics.map(d => [d.title, d.detail, d.next_step].join(' · ')).join('\n'))}>用诊断生成复验草稿</button>
      </>}
    </section>
  </div>
}
