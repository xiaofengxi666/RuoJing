/** 星灵 3D 模型的摄影棚灯光：首页手办（StarSpirit.tsx）和悬浮宠物（pet-scene.ts）共用，保证两处是同一种受光。 */
export const studioLooks = {
  light: {
    exposure: 1, environment: .58,
    sky: '#fff8f1', ground: '#91899b', ambient: .74,
    key: '#fff6e8', keyPower: 1.75,
    fill: '#e1e2f8', fillPower: .69,
    rim: '#e4e1ff', rimPower: .64,
    shadow: '#514963', shadowOpacity: .13,
  },
  dark: {
    exposure: 1.04, environment: .26,
    sky: '#c4c6ff', ground: '#524267', ambient: .34,
    key: '#ffdfbc', keyPower: 2.3,
    fill: '#87a3ff', fillPower: .84,
    rim: '#b7a9ff', rimPower: 2.1,
    shadow: '#090c25', shadowOpacity: .52,
  },
}

/** 主光、补光、轮廓光的位置（相机在 +Z 一侧） */
export const studioLights = {
  key: [-1.65, 2.15, 2.4],
  fill: [2, .55, 1.4],
  rim: [1.15, 1.6, -1.8],
} as const
