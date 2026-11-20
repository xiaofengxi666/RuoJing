import type { MCPFields } from './types'

export function engineMcpDraft(engine: 'ue' | 'unity'): MCPFields {
  const common = { enabled: false, trusted: false, roles: ['modeler', 'motion_designer', 'engine_engineer'], env: {}, headers: {}, args: [] }
  return engine === 'ue'
    ? { ...common, name: 'Unreal MCP', description: '在已打开的 Unreal 工程中检查角色、动作及预渲染结果。', transport: 'http', url: 'http://127.0.0.1:8000/mcp', command: '' }
    : { ...common, name: 'Unity AI Gateway', description: '在所选 Unity 工程中检查角色、动作及预渲染结果。', transport: 'stdio', command: '', url: '' }
}
