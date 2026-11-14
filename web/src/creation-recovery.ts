import type { CreationRequest } from './components/HomePage'
import type { DraftAttachment } from './components/ComposerAttachments'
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

/** Freeze each completed step before continuing, so a failed run resumes in the same project. */
export async function continueCreation(attempt: CreationAttempt, deps: {
  save: (attempt: CreationAttempt) => Promise<void>
  createProject: (request: CreationRequest) => Promise<Project>
  projectCreated: (project: Project) => void
  upload: (pid: string, item: DraftAttachment) => Promise<AttachmentRef>
  run: (pid: string, body: CreationRunBody, requestId: string) => Promise<Run>
}) {
  let current = { ...attempt, error: '' }
  const save = async (patch: Partial<CreationAttempt>) => { current = { ...current, ...patch }; await deps.save(current) }
  await save({})
  if (!current.project) {
    const project = await deps.createProject(current.request)
    deps.projectCreated(project)
    await save({ project })
  }
  const project = current.project!
  if (!current.body) {
    const attachments: AttachmentRef[] = []
    for (const item of current.request.attachments ?? []) {
      let ref = current.uploaded[item.key]
      if (!ref) {
        ref = item.kind === 'upload' ? await deps.upload(project.id, item) : { kind: item.kind, ref: item.ref }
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
