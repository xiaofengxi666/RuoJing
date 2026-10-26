import { useEffect, useState } from 'react'
import { api, errMsg } from '../../api'
import type { Settings, ToolchainEnvironment } from '../../types'
import { Failure, Field, Group } from './controls'

const fields: [keyof Settings['engines'], string, string][] = [
  ['wechat_cli_path', '微信开发者工具 CLI', 'Windows 选择 cli.bat；macOS 选择工具包内的 cli'],
  ['wechat_automator_path', '微信自动化组件', 'miniprogram-automator 包目录（包含 package.json）'],
  ['android_sdk_path', 'Android SDK', 'SDK 根目录；留空读取 ANDROID_HOME'],
  ['android_java_path', 'Android JDK', 'java 可执行文件；可选 Android Studio 自带的 jbr/bin/java'],
  ['android_gradle_path', 'Gradle', 'Gradle 可执行文件；已有工程优先使用自己的 Wrapper'],
  ['android_studio_path', 'Android Studio', 'studio64.exe 或对应平台的启动程序'],
  ['android_serial', 'Android 设备序列号', '留空自动使用唯一已连接设备；多个设备时需要指定'],
  ['android_avd', 'Android 虚拟设备名称', '无已连接设备时启动此 AVD；留空自动使用唯一 AVD'],
]

export default function ToolchainSettings({ value, savedValue, onChange }: {
  value: Settings['engines']; savedValue: Settings['engines']
  onChange: (key: keyof Settings['engines'], value: string) => void
}) {
  const [environments, setEnvironments] = useState<Record<string, ToolchainEnvironment>>({})
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const [loading, setLoading] = useState(true)
  useEffect(() => {
    let active = true
    setLoading(true); setError('')
    api.toolchains().then(data => { if (active) setEnvironments(data) })
      .catch(e => { if (active) setError(errMsg(e)) })
      .finally(() => { if (active) setLoading(false) })
    return () => { active = false }
  }, [savedValue, attempt])
  return <Group title="微信与 Android 开发环境" description="检测运行若境后端的这台电脑。保存配置后重新检测；进入工程可打开开发工具、编译并运行。">
    {fields.map(([key, label, hint]) => <Field key={key} label={label} hint={hint}>
      <input value={value[key] ?? ''} placeholder="留空自动检测" onChange={e => onChange(key, e.target.value)}/>
    </Field>)}
    <button type="button" className="btn" disabled={loading} onClick={() => setAttempt(n => n + 1)}>{loading ? '检测中…' : '重新检测已保存配置'}</button>
    {error && <Failure error={error}/>}
    {!loading && Object.values(environments).map(env => <div key={env.platform}>
      <h3>{env.platform === 'wechat' ? '微信小程序' : 'Android'}</h3>
      {Object.values(env.components).map(item => <p className="pref-hint" style={{ overflowWrap: 'anywhere' }} key={item.name}>
        <strong>{item.name}：{item.configured ? '已找到' : '未找到'}</strong> · {item.path || item.help}
        {!item.configured && item.download_url && <> · <a href={item.download_url} target="_blank" rel="noreferrer">官方安装说明</a></>}
      </p>)}
      {env.notes.map(note => <p className="pref-hint" key={note}>{note}</p>)}
    </div>)}
  </Group>
}
