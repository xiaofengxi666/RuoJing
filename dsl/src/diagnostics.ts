// 编码是公开契约：已发布编码不改含义、不回收；措辞可以改。
// 历史聚合码保留原有严重级别和场景，新诊断优先使用独立编码。
export type Severity = "error" | "warning";
export type DiagnosticDefinition = {
  severities: readonly Severity[];
  title: string;
  cause: string;
  fix: string;
  corpusExempt: string;
};

function entry<const S extends readonly Severity[]>(severities: S, title: string, cause: string, fix: string, corpusExempt = "") {
  return { severities, title, cause, fix, corpusExempt };
}

export const DIAGNOSTICS = {
  RJD0001: entry(["error"], "编译器内部问题", "检查器允许的结构无法由目标后端生成。", "保留最小源码、目标和编译器版本并报告问题；不要改生成物。", "内部不变量：合法用户源码不应触发；由后端专项测试覆盖。"),
  RJD1001: entry(["error"], "块注释未闭合", "/* 后没有对应的 */。", "补上 */，检查是否把后续源码意外包含在注释中。"),
  RJD1002: entry(["error"], "字符串未闭合", "字符串在换行或文件结束前没有匹配的引号。", "补齐引号；字符串换行写成转义序列。"),
  RJD1003: entry(["error"], "颜色字面量无效", "# 后不是三位或六位十六进制颜色。", "使用 #RGB 或 #RRGGBB，例如 #fff 或 #4f8cff。"),
  RJD1004: entry(["error"], "无法识别字符", "源码包含 DSL 词法表以外的字符。", "按行列删除或替换字符，检查全角标点；说明文字放在注释中。"),
  RJD1100: entry(["error"], "DSL 语法错误", "声明、语句或表达式不符合 .rj 语法；该历史聚合码由解析器的多条恢复路径使用。", "先修复最早的语法诊断，按消息补齐标点或使用指南中的合法声明，再重新检查。"),
  RJD1200: entry(["error"], "TypeScript 语法错误", "TypeScript 解析器无法解析 .rj.ts 文本。", "先修复 TypeScript 标点和声明语法，再检查受支持的子集。"),
  RJD1201: entry(["error"], "超出 TypeScript 子集", "使用了任意 TypeScript 具备、但 .rj.ts 不支持的结构。", "按 .rj.ts 指南改写为白名单声明和行为语句；编译器不会执行用户代码。"),
  RJD1500: entry(["error"], "格式化不支持 TypeScript 子集", "rjc fmt 的输入是显式指定的 .rj.ts 文件。", ".rj.ts 使用通用 TypeScript 格式化工具；rjc fmt 用于 .rj 文件。"),
  RJD1501: entry(["error"], "格式化等价校验失败", "格式化结果未保持可解析性、token/注释原文或 AST 等价；原文被保留。", "保留最小输入并报告格式化器问题，不要用未校验结果覆盖源码。", "格式化器内部不变量：正确实现不应由合法源码触发；源码边界回归验证等价契约。"),
  RJD1502: entry(["error"], "格式化期间源码变化", "准备替换源码时，文件已被编辑或不再是普通文件。", "保留当前文件，重新读取最新内容后再运行格式化。"),
  RJD2001: entry(["error"], "名字与内置符号冲突", "声明或局部变量占用了内置、保留名字。", "为声明换名，并同步更新引用；不要重新声明 self、time、none 等内置符号。"),
  RJD2002: entry(["error"], "重复定义", "同一作用域、声明集合、枚举或实体中重复使用了名字。", "删除重复定义或重命名；同目录多个源码文件共享顶层名字。"),
  RJD2003: entry(["error"], "引用未定义", "名字、函数、材质、实体类型或生成目标无法在当前作用域找到。", "检查拼写和作用域，先声明对应 state/prop/let、函数、材质或实体。"),
  RJD2004: entry(["error"], "未知类型", "类型名既不是内置类型，也不是已声明实体或枚举。", "使用 int/float/bool/string/vec2/vec3/color/entity，或已声明实体和枚举名。"),
  RJD2005: entry(["error"], "成员或调用形式错误", "成员不存在，或把类型、函数等符号当成普通值或可调用对象。", "按消息核对成员表；枚举写成 类型.成员，函数带括号，调用仅使用白名单函数。"),
  RJD2100: entry(["error"], "类型不匹配", "初值、赋值、返回值、操作数或条件的类型不符合所在上下文。", "按消息中的期望类型调整表达式；注意 vec2/vec3、枚举和普通字符串的区别。"),
  RJD2101: entry(["error"], "复合赋值不适用", "+=、-= 等操作不能用于目标与值的类型组合。", "改用支持该操作的数值或向量，必要时拆开计算并使用普通赋值。"),
  RJD2102: entry(["error"], "void 上下文返回值", "没有返回值的函数或处理器使用了 return 表达式。", "改为 return，或在允许的函数声明上补充正确返回类型。"),
  RJD2103: entry(["error"], "只读目标不可写", "给枚举成员、内置只读成员或子实体引用本身赋值。", "修改可写的 state/prop/let 或实体属性；不要替换只读引用。"),
  RJD2104: entry(["error"], "赋值目标无效", "赋值左侧不是可写的名字或成员访问。", "把值赋给变量或实体属性，不能赋给字面量、计算或函数调用。"),
  RJD2105: entry(["error"], "调用参数不匹配", "参数数量、参数类型或当前维度需要的向量与函数签名不符。", "按消息中的函数签名调整实参个数和类型。"),
  RJD3001: entry(["error", "warning"], "单例声明数量不合法", "历史聚合码：缺失或重复 game、重复 sky 为 error；多个 camera 为 warning，使用第一个。", "每个工程恰好一个 game，sky 和 camera 各至多一个；检查同目录全部源码。"),
  RJD3002: entry(["error"], "实体组件重复", "同一实体定义了多个 mesh、collider 或 rigidbody。", "每类组件保留一个；多个可见部件使用 child 实体。"),
  RJD3003: entry(["error"], "事件处理器重复", "同一实体存在相同事件键的多个处理器。", "合并相同事件的逻辑；不同碰撞类型可分别定义处理器。"),
  RJD3004: entry(["warning"], "未知材质属性", "材质中使用了不支持的属性名，该属性不会生效。", "检查属性拼写，使用 color/metallic/roughness/emission/emissiveColor/opacity/texture。"),
  RJD3005: entry(["error"], "上下文不合法", "历史聚合码：camera follow 指向没有实例的 prefab，或 break/continue 不在 for 内。", "相机跟随 entity；break/continue 放入 for 循环，或改写控制流。"),
  RJD3006: entry(["warning"], "有返回类型但没有 return", "函数声明了返回类型，函数体却没有 return 语句。", "补充返回相应类型的 return，或调整函数返回类型。"),
  RJD3007: entry(["error"], "未知网格形状", "mesh 形状不在编译器支持的形状表中。", "使用 box/sphere/capsule/cylinder/plane/cone/torus/model/sprite。"),
  RJD3008: entry(["error"], "缺少网格参数", "形状缺少必须的宽度、半径、路径等参数。", "按消息补齐该形状的必需参数。"),
  RJD3009: entry(["warning"], "未知输入名", "on input 使用了预定义输入表之外的名字。", "核对输入表与拼写，使用 jump/action/pause 等受支持输入。"),
  RJD3010: entry(["warning"], "2d 刚体没有重力", "2d 游戏声明了 rigidbody；它只影响碰撞阻挡，不提供重力。", "需要平台跳跃时在逻辑中实现竖直速度和落地规则，或选择 3d 游戏。"),
  RJD3011: entry(["error"], "动作缺少当前实体", "在实体处理器以外调用了隐式作用于 self 的动作。", "把动作放到 entity 的处理器中；支持显式实体参数的动作传入目标实体。"),
  RJD3012: entry(["warning"], "音频未声明", "play 的字面量名字没有对应 audio 声明。", "先声明 audio 名 \"assets/声音.wav\"，并检查播放名字与资产路径。"),
  RJD3013: entry(["error", "warning"], "编译期常量或 UI 锚点不合法", "历史聚合码：repeat/scatter 参数非常量为 error；网格参数非常量或 UI 锚点无效为 warning，使用回退值。", "repeat/scatter/网格参数使用常量；运行时计算放到处理器；UI 使用预设锚点或常量坐标。"),
  RJD3014: entry(["warning"], "scatter 未放满", "区域或 avoid 约束使确定性散布无法放下请求的全部实例。", "扩大散布区域、减少数量或减小避让距离。"),
  RJD3015: entry(["error"], "动画声明冲突", "动画没有关键帧，同时指定 loop/pingpong，或同一关键帧重复写轨道。", "保留至少一个 key，loop/pingpong 二选一，同一关键帧每条轨道只写一次。"),
  RJD3016: entry(["error"], "子实体层级成环", "child 直接或间接包含了自己的父类型。", "按诊断中的环路径移除循环引用，让子实体类型构成无环层级。"),
  RJD3017: entry(["error"], "层级或关键帧常量无效", "子实体变换或关键帧轨道非常量、向量维度错误，或时间为负/重复。", "按轨道使用常量数值、颜色或正确维度的向量，关键帧时间非负且不重复。"),
  RJD3018: entry(["warning"], "动画名字不存在", "动作引用的字面量名字没有出现在目标实体的 anim 声明中。", "按诊断中的已声明动画列表修正名字，或补充对应 anim。"),
  RJD3019: entry(["error"], "编译期展开超限", "repeat 展开超过 5000 个实例。", "缩小区间；需要动态生成时使用处理器内的 for 和 spawn()。"),
  RJD3020: entry(["warning"], "函数没有被调用", "普通 fn 只在被调用时执行；声明了却没有任何处理器、函数、when 或按钮调用它。", "每帧逻辑写进实体的 on update，胜负写成 when 条件 { end(win, \"…\") }，或在需要的地方调用该函数；用不到就删除。"),
  RJD3021: entry(["warning"], "实体重复生成", "实体声明里的 at 已自动生成一个实例，又在同一位置 spawn 了同一实体，运行时会有两个重叠的实例。", "删除多余的 spawn；需要多个实例时放在不同位置。"),
  RJD3022: entry(["warning"], "初始实例的实心碰撞体重叠", "两个位置为常量的初始实例都有非 trigger 碰撞体且互相重叠；运行第一帧会沿穿透最小的轴推开其中一个。省略 collider 时按网格生成实心碰撞体，大块装饰最容易触发。", "纯装饰写 collider none，只需触发事件写 collider … trigger；需要互相阻挡时把初始位置错开。"),
  RJD4000: entry(["error"], "未知目标引擎", "编译目标不在当前能力清单中。", "使用 web/godot/cocos/unreal，或先运行 rjc capabilities 查询。"),
  RJD4001: entry(["error"], "缺少原生扩展实现", "extern fn 没有当前目标所需的 native 实现。", "在 native/<目标>/ 下提供同名函数实现，或删除该 extern；各目标分别提供实现。"),
  RJD4002: entry(["error"], "生成物所有权冲突", "已管理生成文件被修改或删除，或新生成路径已有内容不同的未管理文件。", "备份并检查冲突文件；恢复原生成物或导出到新目录。只删除清单记录仍会遇到未管理文件冲突。"),
  RJD4003: entry(["error"], "目标不支持该形状", "Cocos 3d 的 sprite，或 UE 的 torus/sprite 无法由当前后端生成。", "替换为目标支持的形状，或选择支持该能力的导出目标。"),
  RJD4004: entry(["warning"], "UE 资源要求或形状近似", "UE model 依赖 /Game/Imported/ 资源；不等径 cylinder 使用等径基本圆柱。贴图材质已不属于此降级。", "确认模型及依赖成功导入；要求精确锥台时使用模型资源。"),
  RJD4005: entry(["error"], "UE 资产依赖不完整", "模型、音频、贴图或 glTF 依赖缺失、越界、远程引用或无法解析。", "将全部依赖保存到工程 assets/ 内，修正源码路径和模型本地依赖后重新导出。"),
  // 5xxx：rjc bots 无头试玩在 Node 里执行 Web 生成物时发现的运行期问题，编译检查发现不了。
  RJD5001: entry(["error"], "试玩时运行出错", "无头试玩执行处理器、函数或按钮时抛出异常，这一帧的逻辑中断。常见原因是读取值为 none 的实体引用（尚未赋值或已清空的 entity 变量、未挂接时的 parent），或函数无终止地递归。", "按行号检查该语句：读取实体引用前先判断（如 `if target != none { … }`、`if attached { … }`），递归函数补上终止条件。"),
  RJD5002: entry(["error"], "数值变为 NaN 或无穷", "试玩中实体的位置、旋转、缩放、属性或全局状态变成了 NaN / Infinity，之后的移动、碰撞和显示都会失效。常见原因是除以 0、sqrt 负数，或把这样的结果再传给 move/moveTo。", "在除法和开方前检查分母或参数，例如 `if count > 0 { avg = total / count }`；消息里的字段是最先出问题的位置。"),
  RJD5003: entry(["warning"], "无操作开局即结束", "完全不操作时，游戏在开局 1 秒内就结束了，通常是胜负条件一开始就成立（如 `when score >= 0`），或相关 state 的初值写错。", "检查 when 条件和相关 state 的初值；如果确实是设计（例如极短的开局倒计时），可以忽略。"),
  RJD5004: entry(["warning"], "输入对游戏没有影响", "机器人按方向、跳跃、动作、点按并点击界面按钮，结果与完全不操作的那一局逐帧相同：输入没有改变任何实体或状态。", "确认读取输入的处理器属于实际出场的实体（prefab 要 spawn 才会出现），速度等属性不为 0，移动写在 on update 里。"),
  RJD5005: entry(["warning"], "实体数量失控", "试玩中同时存活的实体超过上限，通常是在 on update 或 on timer 里 spawn 却从不 destroy。", "给生成加数量上限或冷却时间，离开场地或超时的实体及时 destroy。"),
  RJD5006: entry(["warning"], "实体飞出试玩范围", "实体坐标远离开场布局，或可操控的 3D 实体跌过运行时的清理线。", "检查移动单位、速度、地板与碰撞体。长距离旅行或主动传送的玩法可按设计核对这条提示。"),
  RJD5007: entry(["warning"], "有输入时玩法中途停滞", "寻找目标策略在所有种子中都曾改变游戏，随后持续输入至少五秒，状态与实体一直停在同一帧。", "检查阶段切换、移动条件、目标和阻挡物。若玩法有意等待定时器或特定输入，可用该操作在浏览器里复核。"),
  RJD5008: entry(["error"], "结算后数值状态变化", "调用 end() 后，到本帧结束或随后的输入帧，分数等数值状态发生了变化。", "将最后一次计分放在 end() 之前，并保护同帧的后续处理器，避免重复结算。"),
  RJD5009: entry(["error"], "同一种子重开后未恢复开局", "重开后的时间、阶段、状态或初始实体与相同种子的第 0 帧不同。", "按提示检查状态初值、初始实体和重开逻辑，并用相同种子复查。"),
} as const satisfies Record<string, DiagnosticDefinition>;

export type DiagnosticCode = keyof typeof DIAGNOSTICS;
export type CodesFor<S extends Severity> = {
  [C in DiagnosticCode]: S extends (typeof DIAGNOSTICS)[C]["severities"][number] ? C : never;
}[DiagnosticCode];

export function diagnosticHelp(code: string): ({ code: DiagnosticCode } & Omit<DiagnosticDefinition, "corpusExempt">) | undefined {
  if (!Object.hasOwn(DIAGNOSTICS, code)) return undefined;
  const { severities, title, cause, fix } = DIAGNOSTICS[code as DiagnosticCode];
  return { code: code as DiagnosticCode, severities, title, cause, fix };
}
