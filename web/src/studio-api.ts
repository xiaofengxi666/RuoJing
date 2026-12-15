import { request } from './api'
import type { Project } from './types'
import type { components } from './generated/creator-api'

type Data = components['schemas']
const root = (pid: string) => '/api/projects/' + encodeURIComponent(pid)
export const studioApi = {
  previewOrbit: (pid: string, body: Data['MotionExample']) => request<Data['ExamplePreview']>('POST', root(pid) + '/mechanics/motion-example/preview', body),
  keepOrbit: (pid: string, body: Data['KeepMotionExample']) => request<Project>('POST', root(pid) + '/mechanics/motion-example/create', body),
  documentary: (pid: string, body: Data['FilmRequest'], signal?: AbortSignal) => request<Data['DevelopmentFilm']>('POST', root(pid) + '/documentary', body, signal),
  experiments: (pid: string, signal?: AbortSignal) => request<Data['DesignNotebook']>('GET', root(pid) + '/design-experiments', undefined, signal),
  compareVersions: (pid: string, body: Data['VersionTrial']) => request<Data['ComparisonProof']>('POST', root(pid) + '/design-experiments/compare', body),
  experimentProof: (pid: string, id: string) => request<Data['TrialPair']>('GET', root(pid) + '/design-experiments/' + encodeURIComponent(id) + '/proof'),
  saveExperiment: (pid: string, body: Data['SaveExperiment']) => request<Data['DesignNotebook']>('POST', root(pid) + '/design-experiments', body),
  editExperiment: (pid: string, body: Data['EditExperiment']) => request<Data['DesignNotebook']>('POST', root(pid) + '/design-experiments/edit', body),
  director: (pid: string, signal?: AbortSignal) => request<Data['DirectorInfo']>('GET', root(pid) + '/adaptive-director', undefined, signal),
  audition: (pid: string, body: Data['DirectorChange']) => request<Data['CreativePreview']>('POST', root(pid) + '/adaptive-director/preview', body),
  install: (pid: string, body: Data['DirectorChange']) => request<Data['DirectorInfo']>('PUT', root(pid) + '/adaptive-director', body),
  remove: (pid: string, expected_revision: string) => request<Data['DirectorInfo']>('POST', root(pid) + '/adaptive-director/remove', { expected_revision }),
  twin: (pid: string, signal?: AbortSignal) => request<Data['TwinResult']>('GET', root(pid) + '/player-twin', undefined, signal),
  calibrate: (pid: string, data: Data['Calibration']) => request<Data['TwinResult']>('POST', root(pid) + '/player-twin/calibrate', data),
  explore: (pid: string, data: Data['TwinRequest'], signal: AbortSignal) => request<Data['TwinResult']>('POST', root(pid) + '/player-twin/explore', data, signal),
  clearTwin: (pid: string, expected_revision: string) => request<Data['TwinResult']>('POST', root(pid) + '/player-twin/clear', { expected_revision }),
}
