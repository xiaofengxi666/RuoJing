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

// 角色面板：生命、法力与成长。参考原神式探索——法力随时间回复，施法消耗，升级回满。
export const HERO = {
  name: '见习法师',
  title: '见习',
  maxHp: 1000,        // 生命上限
  maxMp: 1200,        // 法力上限
  mpRegen: 32,        // 每秒法力回复
  xpPerLevel: 320,    // 每级所需探索经验
  levelMpBonus: 80,   // 每级法力上限加成
  levelHpBonus: 60,   // 每级生命上限加成
};

export const SPELLS = [
  { id: 'fire', name: '火球', color: '#ff9a3c', cooldown: 0.4, cost: 60, tip: '按住蓄力，松开掷出；会点燃草地' },
  { id: 'gust', name: '疾风', color: '#bfe6ff', cooldown: 1.1, cost: 40, tip: '吹倒前方的草' },
  { id: 'bolt', name: '落雷', color: '#9fc0ff', cooldown: 1.5, cost: 120, tip: '劈向准星所指之处' },
  { id: 'grow', name: '生长', color: '#8be28a', cooldown: 0.9, cost: 50, tip: '让焦土重新长出草' },
];

// post：后期多重采样数（4/2/0），null 关闭泛光与调色直接出图。
export const QUALITY = {
  ultra: { density: 1, pixelRatio: 2, renderScale: 1.14, shadowMap: 4096, post: 4 },
  high: { density: 0.72, pixelRatio: 1.5, renderScale: 1, shadowMap: 2048, post: 2 },
  medium: { density: 0.44, pixelRatio: 1.25, renderScale: 1, shadowMap: 1024, post: 0 },
  low: { density: 0.22, pixelRatio: 1, renderScale: 1, shadowMap: 0, post: null },
};
