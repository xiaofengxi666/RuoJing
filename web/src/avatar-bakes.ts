import type { Asset } from './types'
import type { MotionAdjustment } from './avatar-retarget'

export type BakeWorkflow = { node_id: string; version_id: string; expected_revision: number; attempt_id?: string }
export type BakeMotion = {
  request_id: string; source_asset_id: string; motion_asset_id: string; clip_index: number; action_name: string
  fps: 24 | 30 | 60; adjustment: MotionAdjustment; bake_physics: boolean; export_fbx: boolean
  source_mode: 'working' | 'vrm'; working_file?: string; working_asset_id?: string; workflow?: BakeWorkflow
}
export type MotionBakeJob = {
  id: string; status: 'queued' | 'sampling' | 'saving' | 'checking' | 'review' | 'blocked'
  progress: string; error: string; action_name: string; source_asset_id: string; motion_asset_id: string; created_at: string
  assets: Asset[]; report_url?: string
  validation?: { status: 'passed' | 'failed'; scope: string; checks: { id: string; title: string; status: string; detail: string }[] }
  workflow?: { node_id: string; version_id: string; attempt_id: string }
}
export const motionBakeRunning = (job: MotionBakeJob) => ['queued', 'sampling', 'saving', 'checking'].includes(job.status)
