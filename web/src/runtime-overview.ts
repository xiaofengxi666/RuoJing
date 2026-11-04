export type RuntimeOverview = {
  checked_at: string
  counts: { running: number; queued: number; awaiting_action: number; pending_reports: number }
  items: { project_id: string; project_name: string; run_id: string; title: string; kind: string;
    label: string; detail: string; created_at: string }[]
  problems: { kind: string; detail: string; project_id?: string; project_name?: string }[]
  scheduler: { running: boolean; last_tick_at: string | null }
}
