// 终极连招 —— 若境自制的 3D 特效：three.js 渲染的立体场景，未使用 pixelfx 代码。
//
// 时间线（5.55 秒单次）：把三款攻击特效接成一套连招，前一招收尾时后一招已经起手。
// 0s「能量弹」蓄力，0.85s 出手，1.27s 命中；1.75s「紫电斩」四记快斩，2.53s 雷霆预兆，2.69s 交叉终结斩命中；
// 3.15s「天降陨星」的法阵在落点展开，3.62s 陨星现身，4.07s 落地，之后火柱与裂纹冷却，最后一帧为空。
// 三招的场景各自独立、互不遮挡地叠在同一个锚点上；选「原始」配色时各用各的配色（青蓝、紫电、赤橙），换配色后三招统一。
// 锚点在受击点下方的地面，施法点在它左侧；攻击者在右侧时打开水平镜像。
import * as THREE from 'three'
import type { Effect3DModule } from '../../effects-3d.ts'
import energyBolt from './energy-bolt.ts'
import thunderSlash from './thunder-slash.ts'
import skyMeteor from './sky-meteor.ts'

// 三招各自的起手时刻
const PARTS = [{ module: energyBolt, at: 0 }, { module: thunderSlash, at: 1.75 }, { module: skyMeteor, at: 3.15 }]
const D = PARTS[2].at + skyMeteor.meta.duration

const ultimateCombo: Effect3DModule = {
  meta: {
    // 画幅取三招的并集：左侧留给能量弹的施法点，上方留给落雷与陨星
    size: [360, 304], origin: [216, 232], duration: D, loop: false, fps: 30, unit: 40,
    // 「原始」配色的占位：build 收到的仍是这一组时，三招各用自己的配色
    palette: energyBolt.meta.palette,
    hits: PARTS.flatMap(({ module, at }) => module.meta.hits!.map(hit => ({ ...hit, at: at + hit.at }))),
  },
  build({ palette, seed }) {
    const root = new THREE.Group()
    const parts = PARTS.map(({ module, at }) => {
      const stage = module.build({ palette: palette === ultimateCombo.meta.palette ? module.meta.palette : palette, seed })
      stage.root.visible = false
      root.add(stage.root)
      return { stage, at, duration: module.meta.duration }
    })
    return {
      root,
      face(yaw) { for (const { stage } of parts) stage.face?.(yaw) },
      update(t) {
        for (const { stage, at, duration } of parts) {
          stage.root.visible = t >= at && t < at + duration
          if (stage.root.visible) stage.update(t - at)
        }
      },
    }
  },
}
export default ultimateCombo
