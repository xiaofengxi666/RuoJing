// 拼写建议：只在唯一且足够接近的候选存在时给出，宁可不提示，也不把作者引到错误的名字上。
// 另有一张“其他语言写法”对照表，覆盖距离算法找不到、但模型常从 JS/Python/Godot 带来的名字。

/** 比较时忽略大小写和下划线：playerSpeed、player_speed、PlayerSpeed 视为同一写法。 */
const fold = (s: string): string => s.toLowerCase().replaceAll("_", "");

/** 最优字符串对齐距离（相邻字符交换算一次编辑）。 */
function distance(a: string, b: string): number {
  const d: number[][] = Array.from({ length: a.length + 1 }, (_, i) => [i, ...Array<number>(b.length).fill(0)]);
  for (let j = 1; j <= b.length; j++) d[0]![j] = j;
  for (let i = 1; i <= a.length; i++) {
    for (let j = 1; j <= b.length; j++) {
      const cost = a[i - 1] === b[j - 1] ? 0 : 1;
      let v = Math.min(d[i - 1]![j]! + 1, d[i]![j - 1]! + 1, d[i - 1]![j - 1]! + cost);
      if (i > 1 && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1]) v = Math.min(v, d[i - 2]![j - 2]! + 1);
      d[i]![j] = v;
    }
  }
  return d[a.length]![b.length]!;
}

/** 返回唯一最接近的候选；没有足够接近的或并列时返回 undefined。 */
export function closest(name: string, candidates: Iterable<string>): string | undefined {
  const target = fold(name);
  // 短名字只容一处编辑：nope 与 done 差两处，不应互相建议
  const limit = target.length <= 4 ? 1 : target.length <= 8 ? 2 : 3;
  let best: string | undefined;
  let bestScore = Infinity;
  let tied = false;
  for (const candidate of new Set(candidates)) {
    if (candidate === name) continue;
    const folded = fold(candidate);
    // 只差大小写或下划线时排在任何真实编辑之前
    const score = folded === target ? 0.5 : distance(target, folded);
    if (score > limit || score >= folded.length) continue;
    if (score < bestScore) { best = candidate; bestScore = score; tied = false; }
    else if (score === bestScore && candidate !== best) tied = true;
  }
  return tied ? undefined : best;
}

/** 在已有提示前加上“是不是 X？”；没有候选时原样返回。 */
export function suggestHint(name: string, candidates: Iterable<string>, hint?: string): string | undefined {
  const near = closest(name, candidates);
  return near ? `是不是 ${near}？${hint ?? ""}` : hint;
}

// 名字 → 该写法在 .rj 里的对应写法。只收录在 .rj 中没有同名含义的词。
const FOREIGN_NAMES: Record<string, string> = {
  this: "当前实体写 self",
  null: "空实体引用写 none",
  nil: "空实体引用写 none",
  undefined: "空实体引用写 none",
  Math: "数学函数直接调用，例如 max(a, b)、abs(x)、sqrt(x)，不加 Math.",
  deltaTime: "帧时长写 dt（只在实体处理器里可读）",
  delta: "帧时长写 dt（只在实体处理器里可读）",
  console: "打印用 log(值)",
};

const FOREIGN_FUNCTIONS: Record<string, string> = {
  print: "打印用 log(值)",
  random: "随机数用 rand() 或 rand(最小, 最大)",
  randf: "随机数用 rand() 或 rand(最小, 最大)",
  randint: "随机整数用 randi(含下界, 含上界)",
  randi_range: "随机整数用 randi(含下界, 含上界)",
  randf_range: "随机数用 rand(最小, 最大)",
  length: "向量长度用 len(v)",
  magnitude: "向量长度用 len(v)",
  normalize: "单位向量用 norm(v)",
  normalized: "单位向量用 norm(v)",
  distance: "两点距离用 dist(a, b)",
  distance_to: "两点距离用 dist(a, b)",
  instantiate: "运行时生成实体用 spawn(实体类型, 位置)",
  queue_free: "销毁实体用 destroy(实体)",
};

const FOREIGN_TYPES: Record<string, string> = {
  number: "数值类型写 int 或 float",
  double: "浮点类型写 float",
  integer: "整数类型写 int",
  boolean: "布尔类型写 bool",
  str: "字符串类型写 string",
  Vector2: "二维向量类型写 vec2",
  Vector3: "三维向量类型写 vec3",
  Color: "颜色类型写 color",
};

const lookup = (table: Record<string, string>, name: string): string | undefined =>
  Object.hasOwn(table, name) ? table[name] : undefined;

export const foreignName = (name: string): string | undefined => lookup(FOREIGN_NAMES, name);
export const foreignFunction = (name: string): string | undefined => lookup(FOREIGN_FUNCTIONS, name);
export const foreignType = (name: string): string | undefined => lookup(FOREIGN_TYPES, name);
