import type { components } from './generated/creator-api'

export type ComputerUseCatalog = components['schemas']['ComputerUseCatalog']
export type ComputerUseServer = components['schemas']['ComputerUseServer']

export function matchingMcps(servers: ComputerUseServer[], app: string): ComputerUseServer[] {
  const needle = app.trim().toLowerCase()
  if (!needle) return servers
  if (needle.startsWith('mcp:')) return servers.filter(item => item.id.toLowerCase() === needle.slice(4))
  const exact = servers.filter(item => item.id.toLowerCase() === needle || item.name.toLowerCase() === needle)
  if (exact.length) return exact
  const named = servers.filter(item => item.id.toLowerCase().includes(needle) || item.name.toLowerCase().includes(needle))
  return named.length ? named : servers.filter(item => item.description.toLowerCase().includes(needle))
}

export function serverTarget(server: ComputerUseServer, servers: ComputerUseServer[]): string {
  if (/^(?:blender$|mcp:)|[\]\r\n]/i.test(server.name) || matchingMcps(servers, server.name).length !== 1) {
    return `mcp:${server.id}`
  }
  return server.name
}

export function computerUseRoute(catalog: ComputerUseCatalog, app: string, fullAccess: boolean) {
  const { servers, blender_enabled } = catalog
  if (!app) return { kind: servers.length || blender_enabled || fullAccess ? 'auto' : 'missing' } as const
  if (app.toLowerCase() === 'blender' && blender_enabled) return { kind: 'blender' } as const
  const matches = matchingMcps(servers, app)
  if (matches.length > 1) return { kind: 'ambiguous', matches } as const
  if (matches.length) return { kind: 'mcp', server: matches[0] } as const
  if (/^mcp:/i.test(app)) return { kind: 'unavailable' } as const
  return { kind: fullAccess ? 'host' : 'missing' } as const
}
