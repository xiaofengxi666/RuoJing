// 白膜（blockout）场景：AI 智能体在 Blender 里搭出的灰模场景，前端据此渲染，
// 用户逐个点选灰盒 → 从内置资产库检索匹配 → 用成品模型替换。
//
// 每个灰盒是一个带语义标签的世界包围盒（来自 Blender 的 BOUNDS 脚本）。替换时
// 按该包围盒把候选资产等比缩放、居中、按 anchor 落地/贴墙，所以"包围盒"是白膜
// 与资产之间唯一的对齐语言。
//
// 不依赖 React/three，node --test 直接测（tests/canvas-blockout-scene.test.ts）。

export type Vec3 = [number, number, number]
export type BlockoutAnchor = 'floor' | 'wall' | 'ceiling' | 'free'
export const roleColors = { scenery: 0x8a93a6, player: 0x3788d1, goal: 0x62af60, hazard: 0xde655e, interactive: 0xe0a44e }

/** 一个灰盒槽位。bbox 为世界坐标 [lo, hi]，单位米，Y 轴向上。 */
export type BlockoutSlot = {
  id: string
  label: string
  tag: string
  role?: keyof typeof roleColors
  check_id?: string | null
  bbox: [Vec3, Vec3]
  anchor: BlockoutAnchor
  rotationY: number
  /** 内置资产库里选中的资产 id。 */
  replacedWith?: string
  /** Blender 对齐后导出的项目资产 id；为空时按包围盒在前端即时预览摆放。 */
  fittedAssetId?: string
}

export type BlockoutScene = { version: 1; name: string; slots: BlockoutSlot[] }

/** 内置资产库 catalog.json 里的一条。bbox_size 为米制长宽高。 */
export type CatalogAsset = {
  id: string
  name: string
  tags: string[]
  category: string
  anchor: BlockoutAnchor
  bbox_size: Vec3
  footprint: [number, number]
  model: string
  thumb: string
}

/** Blender BOUNDS 脚本返回的单个物体。name 里的语义标签约定为 "tag.实例名"。 */
export type BlenderObject = { name: string; world_bounding_box: [Vec3, Vec3]; size?: Vec3; ruojing_slot_id?: string;
  ruojing_label?: string; ruojing_tag?: string; ruojing_role?: keyof typeof roleColors; ruojing_check_id?: string }

const EPS = 1e-6

export function slotSize(slot: BlockoutSlot): Vec3 {
  const [lo, hi] = slot.bbox
  return [hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]]
}
export function slotCenter(slot: BlockoutSlot): Vec3 {
  const [lo, hi] = slot.bbox
  return [(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, (lo[2] + hi[2]) / 2]
}
/** 落地面（包围盒最低点 y），替换时资产底部对齐到这里。 */
export function slotFloor(slot: BlockoutSlot): number {
  return slot.bbox[0][1]
}

/** 从 Blender 物体列表构造白膜场景。物体名约定 "tag.实例" 或 "tag"，tag 用于检索。 */
export function sceneFromBlender(name: string, objects: BlenderObject[], previous?: BlockoutScene): BlockoutScene {
  const used = new Set<string>()
  const slots = objects.map((obj): BlockoutSlot => {
    const dot = obj.name.indexOf('.')
    const tag = obj.ruojing_tag ?? (dot > 0 ? obj.name.slice(0, dot) : obj.name).trim().toLowerCase()
    const label = obj.ruojing_label ?? obj.name
    const matches = previous?.slots.filter(s => obj.ruojing_slot_id ? s.id === obj.ruojing_slot_id : s.label === label && s.tag === tag)
    const old = matches?.length === 1 ? matches[0] : undefined
    const id = obj.ruojing_slot_id ?? old?.id ?? `slot_${crypto.randomUUID().replaceAll('-', '')}`
    const checkId = obj.ruojing_check_id ?? old?.check_id
    if (used.has(id)) throw Error('Blender 槽位 ID 重复')
    used.add(id)
    return {
      ...old, id, label, tag, role: obj.ruojing_role ?? old?.role ?? 'scenery',
      bbox: obj.world_bounding_box, check_id: checkId,
      fittedAssetId: checkId === old?.check_id && JSON.stringify(obj.world_bounding_box) === JSON.stringify(old?.bbox) ? old?.fittedAssetId : undefined,
      anchor: old?.anchor ?? 'floor', rotationY: old?.rotationY ?? 0,
    }
  })
  return { version: 1, name, slots }
}

export function getSlot(scene: BlockoutScene, id: string): BlockoutSlot | undefined {
  return scene.slots.find(s => s.id === id)
}

/** 返回新场景，把某槽位标记为已用 assetId 替换（不可变更新）。fittedAssetId 为 Blender 对齐后的项目资产。 */
export function replaceSlot(scene: BlockoutScene, slotId: string, assetId: string, fittedAssetId?: string): BlockoutScene {
  return { ...scene, slots: scene.slots.map(s => {
    if (s.id !== slotId) return s
    const { fittedAssetId: _old, ...rest } = s
    return fittedAssetId ? { ...rest, replacedWith: assetId, fittedAssetId } : { ...rest, replacedWith: assetId }
  }) }
}
/** 返回新场景，撤销某槽位的替换，恢复为白膜。 */
export function clearSlot(scene: BlockoutScene, slotId: string): BlockoutScene {
  return { ...scene, slots: scene.slots.map(s => {
    if (s.id !== slotId) return s
    const { replacedWith: _a, fittedAssetId: _b, ...rest } = s
    return rest
  }) }
}

export function sceneProgress(scene: BlockoutScene): { replaced: number; total: number } {
  return { replaced: scene.slots.filter(s => s.replacedWith).length, total: scene.slots.length }
}

/** 一个候选资产的匹配结果，score 越大越贴合（0~1）。 */
export type AssetMatch = { asset: CatalogAsset; score: number; reasons: string[] }

// 匹配打分：语义标签命中（主）、包围盒长宽高比接近、尺寸量级接近。
// 纯确定性加权，无需任何模型，结果稳定可复现。
const W_TAG = 0.5, W_RATIO = 0.3, W_SCALE = 0.2

function longestEdgeRatio(a: Vec3, b: Vec3): number {
  // 比较两组尺寸的"形状"：按降序归一化后的逐分量比值取最差者。
  const sa = [...a].sort((x, y) => y - x), sb = [...b].sort((x, y) => y - x)
  const na = sa[0] || EPS, nb = sb[0] || EPS
  let worst = 1
  for (let i = 0; i < 3; i++) {
    const ra = sa[i] / na, rb = sb[i] / nb
    const hi = Math.max(ra, rb) || EPS, lo = Math.min(ra, rb)
    worst = Math.min(worst, lo / hi)
  }
  return worst // 0~1，1 表示形状完全一致
}

function scaleCloseness(a: Vec3, b: Vec3): number {
  const va = Math.max(a[0] * a[1] * a[2], EPS), vb = Math.max(b[0] * b[1] * b[2], EPS)
  const ratio = Math.min(va, vb) / Math.max(va, vb)
  // 体积比开立方，换算回线性尺度，量级差更直观。
  return Math.cbrt(ratio)
}

function tagScore(slotTag: string, asset: CatalogAsset): number {
  const tag = slotTag.toLowerCase()
  if (!tag) return 0
  const tags = asset.tags.map(t => t.toLowerCase())
  if (tags.includes(tag) || asset.id.toLowerCase() === tag) return 1
  if (asset.category.toLowerCase() === tag) return 0.6
  // 部分匹配：槽位标签是某资产标签的子串，或反之。
  if (tags.some(t => t.includes(tag) || tag.includes(t))) return 0.5
  return 0
}

/** 为一个槽位在资产库里排序候选，默认返回全部（score 降序）。 */
export function matchAssets(slot: BlockoutSlot, catalog: CatalogAsset[]): AssetMatch[] {
  const size = slotSize(slot)
  return catalog.map(asset => {
    const tag = tagScore(slot.tag, asset)
    const ratio = longestEdgeRatio(size, asset.bbox_size)
    const scale = scaleCloseness(size, asset.bbox_size)
    const score = W_TAG * tag + W_RATIO * ratio + W_SCALE * scale
    const reasons: string[] = []
    if (tag >= 1) reasons.push('标签命中')
    else if (tag > 0) reasons.push('标签相关')
    if (ratio >= 0.85) reasons.push('比例贴合')
    if (scale >= 0.8) reasons.push('尺寸接近')
    return { asset, score: Math.round(score * 1000) / 1000, reasons }
  }).sort((a, b) => b.score - a.score || a.asset.id.localeCompare(b.asset.id))
}

/** 把资产（原始尺寸 assetSize）fit 进槽位包围盒，得到前端预览用的变换。
 *  等比缩放到最紧贴的一维，居中到槽位，按 anchor 落地。真正的精确对齐在 Blender
 *  侧用 bpy 重做一遍并重新导出；这里是替换前的即时预览。 */
export function fitTransform(slot: BlockoutSlot, assetSize: Vec3): { position: Vec3; scale: number; rotationY: number } {
  const target = slotSize(slot)
  const sx = target[0] / Math.max(assetSize[0], EPS)
  const sy = target[1] / Math.max(assetSize[1], EPS)
  const sz = target[2] / Math.max(assetSize[2], EPS)
  const scale = Math.min(sx, sy, sz) // 等比，保证不超出包围盒
  const center = slotCenter(slot)
  const scaledHeight = assetSize[1] * scale
  let y: number
  if (slot.anchor === 'ceiling') y = slot.bbox[1][1] - scaledHeight / 2
  else if (slot.anchor === 'free') y = center[1]
  else y = slotFloor(slot) + scaledHeight / 2 // floor / wall 都落在槽位底面
  return { position: [center[0], y, center[2]], scale, rotationY: slot.rotationY }
}
