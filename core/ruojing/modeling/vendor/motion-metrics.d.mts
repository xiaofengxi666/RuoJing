export type MotionPeak = {
  column: number; time_seconds: number; p99: number; p01: number; stretched: number; below_floor_pct: number | null
  signals: ({ kind: 'stretch' | 'compression' | 'floor'; bone: string; vertex?: number; mesh?: string; count?: number }
    | { kind: 'torso'; bone: string; inside: number; tested: number })[]
}

export type MotionReport = { available: true; edges: number; samples: number; torso_checked: boolean; peaks: MotionPeak[] }
  | { available: false; reason: string }

export function createMotionProbe<Vertex>(meshes: readonly { position: Vertex }[], sampleCount: number): {
  available: boolean
  sample(column: number, seconds: number, visit?: (vertex: Vertex) => void): void
  finishClip(): MotionReport
}
