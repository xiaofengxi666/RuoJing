import type { PermissionMode } from './types'

const KEY = 'ruojing.composerPermission'
type PermissionStorage = Pick<Storage, 'getItem' | 'setItem'>

/** Full access is a confirmation for this mounted composer, never a saved grant. */
export function savedPermissionMode(storage: () => PermissionStorage = () => localStorage): PermissionMode {
  try { return storage().getItem(KEY) === 'ask' ? 'ask' : 'auto' }
  catch { return 'auto' }
}
export function rememberPermissionMode(mode: PermissionMode, storage: () => PermissionStorage = () => localStorage) {
  try { storage().setItem(KEY, mode === 'ask' ? 'ask' : 'auto') }
  catch { /* A preference is optional; the current choice remains in component state. */ }
}
