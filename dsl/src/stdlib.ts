// 标准库签名表：检查器用它做调用类型检查，各引擎后端按同一张表映射实现。
// 这里同时也是“引擎适配规范”的单一来源——新增后端时按本表逐条实现。
//
// 类型名：int/float/bool/string/vec2/vec3/color/entity/result/bounds/void；
// "num" 匹配 int|float，"vec" 匹配 vec2|vec3，"any" 匹配一切（含实体限定 entity:Name）。

export type ArgSpec = { t: string; opt?: boolean };
export type Sig = { args: ArgSpec[]; ret: string; doc?: string };

const num = (t = "num"): ArgSpec => ({ t });

export const STDLIB: Record<string, Sig[]> = {
  // 构造
  vec2: [{ args: [num(), num()], ret: "vec2", doc: "vec2(x, y)" }],
  vec3: [{ args: [num(), num(), num()], ret: "vec3", doc: "vec3(x, y, z)" }, { args: [num()], ret: "vec3" }],
  rgb: [{ args: [num(), num(), num()], ret: "color", doc: "rgb(r, g, b)，0–1" }],
  rgba: [{ args: [num(), num(), num(), num()], ret: "color" }],
  box: [{ args: [{ t: "vec3" }, { t: "vec3" }], ret: "bounds", doc: "box(最小角, 最大角)，用于 scatter" }],

  // 数学
  mul: [{ args: [{ t: "vec" }, num()], ret: "vec", doc: "mul(vector, scalar); TypeScript vector scaling" }],
  min: [{ args: [num(), num()], ret: "num" }],
  max: [{ args: [num(), num()], ret: "num" }],
  clamp: [{ args: [num(), num(), num()], ret: "num" }],
  abs: [{ args: [num()], ret: "num" }, { args: [{ t: "vec" }], ret: "vec" }],
  floor: [{ args: [num()], ret: "int" }],
  ceil: [{ args: [num()], ret: "int" }],
  round: [{ args: [num()], ret: "int" }],
  sqrt: [{ args: [num()], ret: "float" }],
  sin: [{ args: [num()], ret: "float" }],
  cos: [{ args: [num()], ret: "float" }],
  atan2: [{ args: [num(), num()], ret: "float" }],
  pow: [{ args: [num(), num()], ret: "float" }],
  len: [{ args: [{ t: "vec" }], ret: "float", doc: "向量长度" }],
  dist: [{ args: [{ t: "vec" }, { t: "vec" }], ret: "float" }],
  norm: [{ args: [{ t: "vec" }], ret: "vec" }],
  rand: [{ args: [], ret: "float" }, { args: [num(), num()], ret: "float" }],
  randi: [{ args: [num("int"), num("int")], ret: "int", doc: "randi(含下界, 含上界)" }],

  // 转换
  int: [{ args: [{ t: "any" }], ret: "int" }],
  float: [{ args: [{ t: "any" }], ret: "float" }],
  str: [{ args: [{ t: "any" }], ret: "string" }],
  log: [{ args: [{ t: "any" }], ret: "void", doc: "打印到控制台" }],

  // 实体行为（仅在实体处理器/on/when/fn 内可用 self 时按作用域校验）
  move: [{ args: [{ t: "vec" }], ret: "void", doc: "move(速度米/秒)；3d 用 vec3，2d/3d 中 vec2 的 y 为前进" }],
  moveTo: [{ args: [{ t: "vec" }], ret: "void", doc: "直接放到目标点" }],
  impulse: [{ args: [{ t: "vec3" }], ret: "void", doc: "对刚体施加瞬时冲量（跳跃）" }],
  spin: [{ args: [{ t: "vec3" }], ret: "void", doc: "持续旋转，度/秒" }],
  face: [{ args: [{ t: "vec" }], ret: "void", doc: "朝向来向设置 yaw" }],
  destroy: [{ args: [{ t: "entity" }], ret: "void" }],
  spawn: [
    { args: [{ t: "entityType" }], ret: "entity" },
    { args: [{ t: "entityType" }, { t: "vec" }], ret: "entity", doc: "spawn(预制体, 位置)" },
  ],
  play: [{ args: [{ t: "string" }], ret: "void", doc: "播放 audio 声明的声音" }],
  // 关键帧动画：单参数作用于当前实体，双参数作用于指定实体
  animate: [
    { args: [{ t: "string" }], ret: "void", doc: "animate(\"名\") 从头播放 anim 声明的动画" },
    { args: [{ t: "entity" }, { t: "string" }], ret: "void" },
  ],
  stopAnim: [{ args: [{ t: "string" }], ret: "void", doc: "停在当前帧" }, { args: [{ t: "entity" }, { t: "string" }], ret: "void" }],
  animating: [{ args: [{ t: "string" }], ret: "bool", doc: "动画是否在播放" }, { args: [{ t: "entity" }, { t: "string" }], ret: "bool" }],
  // GLB 内嵌模型动作；显式目标也可以是具名子实体，与 anim 关键帧独立。
  playModel: [{ args: [{ t: "entity" }, { t: "string" }, { t: "bool", opt: true }, { t: "num", opt: true }], ret: "void",
    doc: 'playModel(self, "idle", true, 1)：按名字播放模型剪辑，循环默认 true、速度默认 1；重复调用同一动作不重置' }],
  stopModel: [{ args: [{ t: "entity" }], ret: "void", doc: "停止模型动作并清除待播放请求" }],
  modelPlaying: [{ args: [{ t: "entity" }, { t: "string" }], ret: "bool", doc: "模型剪辑已加载且正在播放；加载中返回 false" }],
  // 层级
  attach: [
    { args: [{ t: "entity" }, { t: "entity" }], ret: "void", doc: "attach(子, 父, 相对偏移)：子实体此后跟随父实体" },
    { args: [{ t: "entity" }, { t: "entity" }, { t: "vec" }], ret: "void" },
  ],
  detach: [{ args: [{ t: "entity" }], ret: "void", doc: "解除挂接，留在当前世界位置" }],
  restart: [{ args: [], ret: "void", doc: "重置本局" }],
  end: [{ args: [{ t: "result" }, { t: "string" }], ret: "void", doc: "end(win, \"文字\") 结束游戏" }],
};

// 命名空间成员（input.*）
export const NAMESPACES: { input: Record<string, Sig[]> } = {
  input: {
    axis2: [{ args: [{ t: "string" }], ret: "vec2", doc: "input.axis2(\"move\") → (右, 前)" }],
    pressed: [{ args: [{ t: "string" }], ret: "bool", doc: "本帧按下" }],
    down: [{ args: [{ t: "string" }], ret: "bool", doc: "按住中" }],
    pointer: [{ args: [], ret: "vec2", doc: "指针位置，归一化 -1..1" }],
    tap: [{ args: [], ret: "bool", doc: "本帧有点按" }],
  },
};

// 实体成员（self/other/e.position …）
export const ENTITY_MEMBERS: Record<string, string> = {
  position: "vec3",
  rotation: "vec3",
  scale: "vec3",
  tag: "string",
  alive: "bool",
  offset: "vec3",      // 相对父实体的位置（仅挂接时有意义）
  parent: "entity",    // 父实体；未挂接时为空，先判断 attached
  attached: "bool",
};
export const READONLY_MEMBERS = new Set(["tag", "alive", "parent", "attached"]);
// 作用于当前实体的动画函数（单参数形式需要 self）
export const ANIM_FNS = new Set(["animate", "stopAnim", "animating"]);

// 常量
export const CONSTANTS: Record<string, string> = {
  dt: "float",
  time: "float",
  win: "result",
  lose: "result",
  self: "entity",
  grounded: "bool",
  input: "input",
};

// 预定义输入名（键盘 + 触屏约定，见 engines/guides/dsl.md）
export const INPUT_NAMES = new Set(["move", "jump", "action", "pause"]);

export const SHAPES: Record<string, { params: string[]; required?: string[] }> = {
  box: { params: ["size", "width", "height", "depth"] },
  sphere: { params: ["radius"] },
  capsule: { params: ["radius", "height"] },
  cylinder: { params: ["radius", "height", "radiusTop", "radiusBottom"] },
  plane: { params: ["size", "width", "height"] },
  cone: { params: ["radius", "height"] },
  torus: { params: ["radius", "tube"] },
  model: { params: ["path"], required: ["path"] },
  sprite: { params: ["path", "size"], required: ["path"] },
};

export const MATERIAL_PROPS = new Set(["color", "metallic", "roughness", "emission", "opacity", "texture", "emissiveColor"]);
