import type { CreationRequest } from './components/home/HomePage'
import type { DraftAttachment } from './components/team/ComposerAttachments'
import type { AttachmentRef, Project, Run } from './types.ts'

export type CreationRunBody = Omit<CreationRequest, 'engine' | 'dimension' | 'attachments'> & { attachments: AttachmentRef[] }
export type CreationAttempt = {
  version: 1; id: string; request: CreationRequest; project?: Project
  uploaded: Record<string, AttachmentRef>; body?: CreationRunBody; error: string
}

export function creationRequestKey(request: CreationRequest): string {
  return JSON.stringify(request, (_key, value) => {
    if (typeof File !== 'undefined' && value instanceof File)
      return { name: value.name, size: value.size, type: value.type, lastModified: value.lastModified }
    return value && typeof value === 'object' && !Array.isArray(value)
      ? Object.fromEntries(Object.keys(value).sort().map(key => [key, value[key]])) : value
  })
}

/** Stable across retries/reloads; arbitrary attachment keys never become request paths. */
export async function uploadRequestId(scope: string, key: string): Promise<string> {
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(JSON.stringify([scope, key])))
  return 'upload_' + [...new Uint8Array(digest)].map(byte => byte.toString(16).padStart(2, '0')).join('')
}

/** Freeze each completed step before continuing, so a failed run resumes in the same project. */
export async function continueCreation(attempt: CreationAttempt, deps: {
  save: (attempt: CreationAttempt) => Promise<void>
  createProject: (request: CreationRequest, requestId: string) => Promise<Project>
  projectCreated: (project: Project) => void
  upload: (pid: string, item: DraftAttachment, requestId: string) => Promise<AttachmentRef>
  run: (pid: string, body: CreationRunBody, requestId: string) => Promise<Run>
}) {
  let current = { ...attempt, error: '' }
  const save = async (patch: Partial<CreationAttempt>) => { current = { ...current, ...patch }; await deps.save(current) }
  await save({})
  if (!current.project) {
    const project = await deps.createProject(current.request, current.id)
    deps.projectCreated(project)
    await save({ project })
  }
  const project = current.project!
  if (!current.body) {
    const attachments: AttachmentRef[] = []
    for (const item of current.request.attachments ?? []) {
      let ref = current.uploaded[item.key]
      if (!ref) {
        ref = item.kind === 'upload' ? await deps.upload(project.id, item, await uploadRequestId(current.id, item.key)) : {
          kind: item.kind, ref: item.ref, ...(item.kind === 'asset' && item.effectUsage ? { effect_usage: item.effectUsage } : {}),
        }
        await save({ uploaded: { ...current.uploaded, [item.key]: ref } })
      }
      attachments.push(ref)
    }
    const { engine: _engine, dimension: _dimension, attachments: _attachments, ...request } = current.request
    await save({ body: { ...request, attachments } })
  }
  const run = await deps.run(project.id, current.body!, current.id)
  return { project, run }
}

// IndexedDB preserves local File objects as well as settings; localStorage cannot retain files.
const DB = 'ruojing.creation-recovery.v1', STORE = 'attempts'
async function database(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(DB, 1)
    request.onupgradeneeded = () => { request.result.createObjectStore(STORE) }
    request.onsuccess = () => resolve(request.result)
    request.onerror = () => reject(request.error)
    request.onblocked = () => reject(new Error('制作请求存储正在被其他窗口占用'))
  })
}
async function transaction<T>(mode: IDBTransactionMode, action: (store: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  const db = await database()
  return new Promise((resolve, reject) => {
    const tx = db.transaction(STORE, mode), request = action(tx.objectStore(STORE))
    tx.oncomplete = () => { db.close(); resolve(request.result) }
    tx.onerror = tx.onabort = () => { db.close(); reject(tx.error ?? request.error) }
  })
}
export async function readCreations(scope: string): Promise<CreationAttempt[]> {
  const records = await transaction<{ scope: string; attempt: CreationAttempt }[]>('readonly', store => store.getAll())
  return records.filter(record => record.scope === scope && record.attempt?.version === 1 && record.attempt.request?.prompt)
    .map(record => record.attempt)
}
export function saveCreation(scope: string, attempt: CreationAttempt) {
  return transaction('readwrite', store => store.put({ scope, attempt }, `${scope}:${attempt.id}`))
}
export function removeCreation(scope: string, id: string) {
  return transaction('readwrite', store => store.delete(`${scope}:${id}`))
}
