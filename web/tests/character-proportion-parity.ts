import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { Box3, Mesh, Texture, Vector3 } from 'three'
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js'
import { applyProportions, glbParts, rememberTransforms } from '../src/model-transforms.ts'

const [source, target, adjustment] = process.argv.slice(2)
async function load(filename: string) {
  const bytes = await readFile(filename)
  const loader = new GLTFLoader().register(() => ({ name: 'geometry-only-no-image-decoder', loadTexture: async () => new Texture() }))
  return loader.parseAsync(bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength), '')
}
const [preview, saved] = await Promise.all([load(source), load(target)])
const parts = glbParts(preview.scene, object => preview.parser.associations.get(object)?.nodes, preview.parser.json.nodes)
const edit = JSON.parse(adjustment)
assert.ok(edit.part_names.every((name: string) => name in parts.labels))
const bounds = applyProportions(preview.scene, rememberTransforms(preview.scene), edit, parts.ids)
const reloadedBounds = new Box3().setFromObject(saved.scene, true)
function vertices(model: typeof preview) {
  const result = [] as Vector3[]
  model.scene.updateMatrixWorld(true)
  model.scene.traverse(object => {
    if (!(object instanceof Mesh)) return
    for (let index = 0; index < object.geometry.attributes.position.count; index++) {
      result.push(object.getVertexPosition(index, new Vector3()).applyMatrix4(object.matrixWorld))
    }
  })
  return result
}
const draftVertices = vertices(preview), fileVertices = vertices(saved)
assert.ok(draftVertices.length && draftVertices.length === fileVertices.length)
const maxError = draftVertices.reduce((err, vertex, index) => Math.max(err, vertex.distanceTo(fileVertices[index])), 0)
assert.ok(maxError < 1e-6, `Vertex deviation: ${maxError} m`)
console.log(JSON.stringify({ preview: bounds.getSize(new Vector3()).toArray(), saved: reloadedBounds.getSize(new Vector3()).toArray(),
  vertices: draftVertices.length, max_vertex_error_m: maxError }))
