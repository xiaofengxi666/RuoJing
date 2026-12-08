import { execFileSync } from 'node:child_process'
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import openapiTS, { astToString } from 'openapi-typescript'
import ts from 'typescript'

const core = new URL('../../core/', import.meta.url)
const venv = fileURLToPath(new URL(process.platform === 'win32' ? '../.venv/Scripts/python.exe' : '../.venv/bin/python', core))
const { openapi, runtimes } = JSON.parse(execFileSync(
  process.env.RUOJING_CONTRACT_PYTHON || (existsSync(venv) ? venv : 'python'),
  ['-m', 'scripts.export_web_contracts'],
  { cwd: fileURLToPath(core), encoding: 'utf8', maxBuffer: 8 * 1024 * 1024 },
))
const generated = new URL('../src/generated/', import.meta.url)
const httpMethods = new Set(['get', 'post', 'put', 'patch', 'delete', 'options', 'head', 'trace'])
// Inline HTTP contracts so `paths` can be used directly by openapi-fetch.
const creatorPaths = Object.fromEntries(Object.entries(openapi.paths).map(([path, definition]) => [path,
  Object.fromEntries(Object.entries(definition).map(([method, operation]) => {
    if (!httpMethods.has(method)) return [method, operation]
    const { operationId: _id, ...inline } = operation
    return [method, inline]
  })),
]))
const ast = await openapiTS({ ...openapi, paths: creatorPaths }, { alphabetize: true, defaultNonNullable: false })
const paths = ast.find(node => ts.isInterfaceDeclaration(node) && node.name.text === 'paths')
const compact = ts.transform(paths, [context => {
  const visit = node => {
    if (ts.isPropertySignature(node)) {
      if (node.questionToken && node.type?.kind === ts.SyntaxKind.NeverKeyword) return undefined
      const property = ts.visitEachChild(node, visit, context)
      if (!property.type || !ts.isTypeLiteralNode(property.type)) return property
      if (node.name.text === 'parameters' && !property.type.members.length) return undefined
      if (ts.isNumericLiteral(node.name) || ['parameters', 'requestBody', 'headers', 'content'].includes(node.name.text)) {
        ts.setEmitFlags(property.type, ts.EmitFlags.SingleLine)
      }
      return property
    }
    return ts.visitEachChild(node, visit, context)
  }
  return root => ts.visitNode(root, visit)
}])
const apiTypes = astToString(compact.transformed, { formatOptions: { removeComments: true } }) + astToString(
  ast.filter(node => node !== paths && node.name?.text !== 'operations'),
)
compact.dispose()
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
