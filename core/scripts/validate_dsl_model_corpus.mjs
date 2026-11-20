// Runs the separately installed Khronos validator; model files never enter the source tree.
import { readFile, writeFile, mkdir } from 'node:fs/promises'
import path from 'node:path'
import { createRequire } from 'node:module'

const [outputArg, validatorArg] = process.argv.slice(2)
if (!outputArg || !validatorArg) throw Error('Usage: node validate_dsl_model_corpus.mjs <corpus output> <gltf-validator module>')
const output = path.resolve(outputArg)
const validator = createRequire(import.meta.url)(path.resolve(validatorArg))
const corpus = JSON.parse(await readFile(path.join(output, 'corpus.json'), 'utf8'))
await mkdir(path.join(output, 'source-validation'), { recursive: true })
const rows = []
for (const sample of corpus.cases) {
  if (!sample.prepared) continue
  const file = path.join(output, 'game', sample.source)
  const directory = path.dirname(file)
  try {
    const report = await validator.validateBytes(new Uint8Array(await readFile(file)), {
      uri: path.basename(file), maxIssues: 500,
      externalResourceFunction: async uri => {
        const target = path.resolve(directory, decodeURIComponent(uri))
        const relative = path.relative(directory, target)
        if (relative.startsWith('..') || path.isAbsolute(relative)) throw Error('Dependency escapes sample directory')
        return new Uint8Array(await readFile(target))
      },
    })
    await writeFile(path.join(output, 'source-validation', sample.id + '.json'), JSON.stringify(report, null, 2) + '\n')
    rows.push({ id: sample.id, errors: report.issues.numErrors, warnings: report.issues.numWarnings,
      codes: [...new Set(report.issues.messages.map(m => m.code))], report: 'source-validation/' + sample.id + '.json' })
  } catch (error) {
    rows.push({ id: sample.id, error: String(error) })
  }
  console.log('VALIDATE', sample.id, sample.name, JSON.stringify(rows.at(-1)))
}
await writeFile(path.join(output, 'source-validation.json'), JSON.stringify({ version: validator.version(), cases: rows }, null, 2) + '\n')
