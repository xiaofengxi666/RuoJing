import { BUILD_CAPABILITIES } from '../../dsl/src/capabilities.ts'

export const isLocalToolchain = (engine: string) => engine === 'wechat' || engine === 'android'
export const wechatPreviewHint = '在工程页选择「编译预览二维码」并导出，用微信扫码试玩。小游戏可在二维码下登记设备、步骤和结果。'
export function exportTargets(engine: string): [string, string][] {
  const exports: Record<string, { id: string; label: string }[]> = BUILD_CAPABILITIES.exports
  return (exports[engine] ?? []).map(target => [target.id, target.label])
}
export function verificationLabel(value?: string): string {
  const labels: Record<string, string> = BUILD_CAPABILITIES.verification
  return value ? labels[value] ?? value : ''
}
