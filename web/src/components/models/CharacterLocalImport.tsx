import { useState } from 'react'
import { api, errMsg } from '../../api'
import type { Asset } from '../../types'
import { useMedia } from '../canvas/useCanvasMedia'

export default function CharacterLocalImport({ disabled, imported, busyChanged }: { disabled: boolean; imported: (asset: Asset) => void; busyChanged?: (busy: boolean) => void }) {
  const media = useMedia()!
  const [busy, setBusy] = useState(false), [error, setError] = useState('')
  if (!window.ruojing?.selectModelFile) return null
  return <div><button type="button" disabled={disabled || busy} onClick={async () => {
    setBusy(true); busyChanged?.(true); setError('')
    try {
      const path = await window.ruojing!.selectModelFile!()
      if (!path) return
      const asset = await api.importLocalModel(media.pid, path, crypto.randomUUID())
      media.rememberAssets([asset]); imported(asset)
    } catch (e) { setError(errMsg(e)) } finally { setBusy(false); busyChanged?.(false) }
  }}>{busy ? '正在导入…' : '从本机路径导入模型（≤ 200 MB）'}</button>{error && <p className="cw-error" role="alert">{error}</p>}</div>
}
