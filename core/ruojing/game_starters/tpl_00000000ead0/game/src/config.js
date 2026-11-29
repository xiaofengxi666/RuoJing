// 规则、法术与画质档位集中在这里，改造时优先改这份数据。
export const RULES = {
  lanterns: 6,          // 石灯数量
  trialSeconds: 150,    // 试炼限时
  lightRadius: 3.4,     // 火球或落雷落在这个距离内即可点亮石灯
  walkSpeed: 5.2,
  sprintSpeed: 8.6,
  jumpSpeed: 6.8,
  gravity: 19,
  boundary: 98,         // 可活动半径
  aimRange: 60,
};

export const SPELLS = [
  { id: 'fire', name: '火球', color: '#ff9a3c', cooldown: 0.4, tip: '按住蓄力，松开掷出；会点燃草地' },
  { id: 'gust', name: '疾风', color: '#bfe6ff', cooldown: 1.1, tip: '吹倒前方的草' },
  { id: 'bolt', name: '落雷', color: '#9fc0ff', cooldown: 1.5, tip: '劈向准星所指之处' },
  { id: 'grow', name: '生长', color: '#8be28a', cooldown: 0.9, tip: '让焦土重新长出草' },
];

export const QUALITY = {
  high: { density: 1, pixelRatio: 1.5, shadows: true },
  medium: { density: 0.55, pixelRatio: 1.25, shadows: true },
  low: { density: 0.28, pixelRatio: 1, shadows: false },
};
