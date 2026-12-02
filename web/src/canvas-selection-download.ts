import { strToU8, zipSync } from 'three/addons/libs/fflate.module.js'
import { resourceBlob, saveDownload } from './api'
import { isGenerationNode } from './canvas'
import type { Asset, CanvasDoc } from './types'

const filename = (name: string) => name.replace(/[<>:"/\\|?*\u0000-\u001f]/g, '_')

export async function downloadCanvasSelection(doc: CanvasDoc, assets: Asset[], name: string) {
  const files: Record<string, Uint8Array> = {
    '画布子图.json': strToU8(JSON.stringify({ format: 'ruojing-canvas', version: 1, kind: 'template', name, doc }, null, 2)),
  }
  const byId = new Map(assets.map(asset => [asset.id, asset]))
  for (const [i, node] of doc.nodes.entries()) {
    const base = `${i + 1}-${filename(node.name)}`
    if (node.type === 'text' || node.type === 'note') {
      const text = node.type === 'text' ? node.data.output_text || node.data.prompt : node.data.text
      if (text) files[base + '.txt'] = strToU8(text)
    } else if ((isGenerationNode(node) || node.type === 'effect') && node.data.asset_id) {
      const asset = byId.get(node.data.asset_id)
      if (!asset) throw Error(`「${node.name}」的素材尚未载入或已移除`)
      const blob = await resourceBlob(asset.url)
      const ext = asset.path.match(/\.[a-z0-9]{1,10}$/i)?.[0] ?? '.bin'
      files[base + ext] = new Uint8Array(await blob.arrayBuffer())
    }
  }
  const archive = zipSync(files, { level: 0 })
  saveDownload(new Blob([archive as Uint8Array<ArrayBuffer>], { type: 'application/zip' }), filename(name) + '.zip')
}
