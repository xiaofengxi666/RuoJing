/** Actual HTTP routes with synthetic in-flight activity; never connect to Blender. */
import assert from 'node:assert/strict';
import { once } from 'node:events';
import fs from 'node:fs';
import http from 'node:http';
import net from 'node:net';
import path from 'node:path';
import { setTimeout as delay } from 'node:timers/promises';
import { fileURLToPath } from 'node:url';

const output = path.resolve(process.argv[2] || '.validation-blender-idle');
fs.mkdirSync(output, { recursive: true });
const runtime = new URL('../../integrations/dsh-blender-plugin/runtime/', import.meta.url);
const report = { scope: '真实 Node HTTP 路由与合成在途计数；未连接真实 Blender 或界面', ok: false };

// Keep the addon address reserved by this fixture, so startup cannot contact a
// user's Blender. The synthetic peer closes connections without executing code.
let connections = 0;
const addon = net.createServer(socket => { connections += 1; socket.destroy(); });
addon.listen(0, '127.0.0.1');
await once(addon, 'listening');
const config = path.join(output, 'synthetic-config.json');
fs.writeFileSync(config, '{}');
Object.assign(process.env, {
  DSH_BLENDER_CONFIG: config,
  DSH_BLENDER_WORKDIR: path.join(output, 'runtime'),
  DSH_BLENDER_ADDON_HOST: '127.0.0.1',
  DSH_BLENDER_ADDON_PORT: String(addon.address().port),
  DSH_BLENDER_ADDON_PROTOCOL: 'flat',
});

const originalCreateServer = http.createServer;
let backend;
try {
  // Capture the real server handle solely to discover its ephemeral port and
  // close it afterwards. Requests still run through the production handler.
  http.createServer = (...args) => (backend = originalCreateServer(...args));
  process.argv = [process.argv[0], fileURLToPath(new URL('server.mjs', runtime)), '--port', '0'];
  await import(new URL('server.mjs', runtime));
  http.createServer = originalCreateServer;
  if (!backend.listening) await once(backend, 'listening');
  const base = `http://127.0.0.1:${backend.address().port}`;
  const get = async route => {
    const response = await fetch(base + route, { signal: AbortSignal.timeout(3000) });
    assert.equal(response.status, 200);
    return response.json();
  };
  const { viewStore, AUTO_CAPTURE_QUIET_S } = await import(new URL('viewstore.mjs', runtime));
  const deadline = Date.now() + 5000;
  while (!(await get('/health')).blender_quiet && Date.now() < deadline) await delay(100);
  assert.equal((await get('/health')).blender_quiet, true);
  const before = viewStore.snapshot();
  const connectionsBefore = connections;

  viewStore.beginCommand();
  try {
    assert.equal((await get('/health')).blender_quiet, false);
  } finally {
    viewStore.endCommand();
  }
  assert.equal((await get('/health')).blender_quiet, false);
  await delay(AUTO_CAPTURE_QUIET_S * 1000 + 50);
  assert.equal((await get('/health')).blender_quiet, true);
  assert.deepEqual((await get('/host/ready')).ui, { seen: false, age_ms: null, kind: null });
  assert.equal(connections, connectionsBefore);
  assert.equal(viewStore.snapshot().seq, before.seq);
  assert.equal(viewStore.snapshot().scene_version, before.scene_version);
  Object.assign(report, {
    ok: true,
    checks: ['busy_not_idle', 'quiet_period_required', 'idle_confirmed', 'no_ui_watcher',
      'no_addon_contact_from_polling', 'no_capture_or_scene_change'],
  });
} catch (error) {
  report.error = String(error.stack || error);
  process.exitCode = 1;
} finally {
  http.createServer = originalCreateServer;
  if (backend?.listening) {
    backend.closeAllConnections();
    await new Promise(resolve => backend.close(resolve));
  }
  await new Promise(resolve => addon.close(resolve));
  fs.writeFileSync(path.join(output, 'result.json'), JSON.stringify(report, null, 2));
  console.log(JSON.stringify(report));
}
