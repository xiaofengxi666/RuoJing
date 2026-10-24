export const isLocalToolchain = (engine: string) => engine === 'wechat' || engine === 'android'
export function exportTargets(engine: string): [string, string][] {
  if (engine === 'aot') return [['web', 'Web 浏览器'], ['windows', 'Windows 原生窗口']]
  if (engine === 'wechat') return [['source', '微信工程源码'], ['preview', '编译预览二维码']]
  if (engine === 'android') return [['android', 'Android 调试 APK'], ['source', 'Android 工程源码']]
  return []
}
export const verificationLabel = (value?: string) => ({
  environment_detected: '环境已检测', source_checked: '源码检查通过', source_exported: '源码已打包',
  compiled: '编译通过', open_requested: '已请求打开开发工具', runtime_observed: '启动与运行时检查通过', unverified: '运行尚未验证',
})[value ?? ''] ?? ''
