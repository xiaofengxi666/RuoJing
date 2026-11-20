import { BUILD_CAPABILITIES } from '../../dsl/src/capabilities.ts'

export const isLocalToolchain = (engine: string) => engine === 'wechat' || engine === 'android'
export function exportTargets(engine: string): [string, string][] {
  const exports: Record<string, { id: string; label: string }[]> = BUILD_CAPABILITIES.exports
  return (exports[engine] ?? []).map(target => [target.id, target.label])
}
export function verificationLabel(value?: string): string {
  const labels: Record<string, string> = BUILD_CAPABILITIES.verification
  return value ? labels[value] ?? value : ''
}
