#!/usr/bin/env node
// Run the bridge in the process owned by the desktop shell. The upstream
// server handles command-line arguments and shutdown signals itself.
if (Number(process.versions.node.split('.')[0]) < 20) {
  throw new Error('Blender 实时后端需要 Node.js 20 或更高版本')
}
await import('./runtime/server.mjs')
