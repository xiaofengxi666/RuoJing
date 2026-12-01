import { execFileSync } from 'node:child_process'
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import openapiTS, { astToString } from 'openapi-typescript'

const core = new URL('../../core/', import.meta.url)
const venv = fileURLToPath(new URL(process.platform === 'win32' ? '../.venv/Scripts/python.exe' : '../.venv/bin/python', core))
const { openapi, runtimes } = JSON.parse(execFileSync(
  process.env.RUOJING_CONTRACT_PYTHON || (existsSync(venv) ? venv : 'python'),
  ['-m', 'scripts.export_web_contracts'],
  { cwd: fileURLToPath(core), encoding: 'utf8', maxBuffer: 8 * 1024 * 1024 },
))
const generated = new URL('../src/generated/', import.meta.url)
const apiTypes = astToString(await openapiTS(openapi, { alphabetize: true, defaultNonNullable: false }))
const outputs = [
  [new URL('creator-api.ts', generated), '// Generated from FastAPI. Run npm run contracts:generate to update.\n' + apiTypes],
  [new URL('ruojing/agent-runtimes.json', core), JSON.stringify(Object.fromEntries(runtimes), null, 2) + '\n'],
]

if (process.argv.includes('--check')) {
  for (const [file, content] of outputs) {
    let saved
    try { saved = readFileSync(file, 'utf8').replaceAll('\r\n', '\n') }
    catch (error) { if (error.code !== 'ENOENT') throw error }
    if (saved !== content) {
      process.exitCode = 1
      console.error(`${fileURLToPath(file)} is stale. Run npm run contracts:generate in web/.`)
    }
  }
} else {
  mkdirSync(generated, { recursive: true })
  for (const [file, content] of outputs) writeFileSync(file, content, 'utf8')
}
