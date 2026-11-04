import { build } from 'esbuild'
import { mkdir, copyFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'
import path from 'node:path'

const root = fileURLToPath(new URL('../..', import.meta.url))
const output = path.join(root, 'core/ruojing/modeling/vendor')
await mkdir(output, { recursive: true })
await build({ entryPoints: [path.join(root, 'web/scripts/avatar-baker.ts')], outfile: path.join(output, 'avatar-baker.mjs'),
  platform: 'node', target: 'node20', format: 'esm', bundle: true, minify: true, legalComments: 'eof' })
await copyFile(path.join(root, 'web/node_modules/three/LICENSE'), path.join(output, 'THREE_LICENSE.txt'))
await copyFile(path.join(root, 'web/node_modules/@pixiv/three-vrm/LICENSE'), path.join(output, 'PIXIV_LICENSE.txt'))
console.log('Offline VRMA sampler bundled with the viewer runtime and full licenses')
