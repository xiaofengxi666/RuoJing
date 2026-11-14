import type { ProductionRoute, RunMode } from './types'

export const PRODUCTION_ROUTE_LABELS: Record<ProductionRoute, string> = {
  auto: '自动选择技术', engine: '项目引擎内制作', html: 'HTML 程序化', blender: 'Blender 建模',
}

export function routeForEngine(route: ProductionRoute, engine: string): ProductionRoute {
  return route === 'html' && engine !== 'web' ? 'auto' : route
}

export function productionRouteIssue(route: ProductionRoute, mode: RunMode, role: string): string {
  if (mode !== 'expert') return ''
  if (route === 'html' && role === 'modeler') return 'HTML 程序化建模请选网页工程师，或切换自动安排。'
  if (route === 'blender' && role !== 'modeler') return 'Blender 建模请选 3D 建模师，或切换自动安排。'
  return ''
}
