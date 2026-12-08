import { useEffect, useRef, useState } from 'react'
import { api, errMsg } from '../../api'
import type { EnginePathKey, EnginePaths, Settings } from '../../types'
import { Failure, Field, Group } from './controls'
import ToolchainSettings from './ToolchainSettings'

const tools: [EnginePathKey, string][] = [
  ['godot_path', 'Godot'], ['blender_path', 'Blender'], ['cocos_creator_path', 'Cocos Creator'],
  ['unity_path', 'Unity'], ['unreal_path', 'Unreal Engine'], ['browser_path', '浏览器'], ['node_path', 'Node.js'],
  ['ffmpeg_path', 'FFmpeg'], ['ffprobe_path', 'ffprobe'],
]

export default function EngineSettings({ value, savedValue, onChange, onDetected }: {
  value: Settings['engines']
  savedValue: Settings['engines']
  onChange: (key: keyof Settings['engines'], value: string) => void
  onDetected: (paths: EnginePaths) => void
}) {
  const [paths, setPaths] = useState<EnginePaths | null>(null)
  const [detecting, setDetecting] = useState(true)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const autofilled = useRef(false)

  useEffect(() => {
    let active = true
    setDetecting(true); setError('')
    api.enginePaths().then(result => {
      if (!active) return
      setPaths(result)
      if (!autofilled.current) { autofilled.current = true; onDetected(result) }
    }).catch(e => { if (active) setError(errMsg(e)) })
      .finally(() => { if (active) setDetecting(false) })
    return () => { active = false }
  }, [savedValue, onDetected, attempt])

  return <><Group title="本机引擎与工具路径" description="检测到的路径会自动填入空白项，点击保存设置后写入配置。也可手动修改路径，保存后重新检测。">
    {error && <Failure error={`路径检测失败：${error}`} retry={() => setAttempt(current => current + 1)}/>}
    {tools.map(([key, name]) => {
      const path = paths?.[key]
      const pending = value[key] !== savedValue[key] && value[key] !== path
      const ok = !detecting && !error && !pending && !!path
      const status = detecting ? '检测中…' : error ? '检测失败' : pending ? '待保存检测' : path ? '已检测到' : '未检测到'
      const hint = ok && value[key] !== path ? `当前使用：${path}` : undefined
      return <div className="pref-engine" key={key}>
        <div><Field label={name} hint={hint}><input value={value[key] ?? ''} placeholder="留空自动检测" onChange={e => onChange(key, e.target.value)}/></Field></div>
        <span className={'pref-tag ' + (ok ? 'published' : '')} role="status">{status}</span>
      </div>
    })}
    <Field label="Godot 源码目录" hint="供专家离线查阅 API。"><input value={value.godot_source} onChange={e => onChange('godot_source', e.target.value)}/></Field>
    <Field label="Cocos 源码目录"><input value={value.cocos_source} onChange={e => onChange('cocos_source', e.target.value)}/></Field>
  </Group><ToolchainSettings value={value} savedValue={savedValue} onChange={onChange}/></>
}
