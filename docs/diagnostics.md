# RJD 诊断参考

此文件由 `dsl/scripts/generate-diagnostics.ts` 生成。人工维护的标题、成因和修法位于 `dsl/src/diagnostics.ts`；消息表达式与位置取自源码。

编码及其含义是契约，消息措辞可以调整。已发布编码不回收、不挪作他用；新增诊断使用新编码。RJD3001、RJD3013 是保留兼容的历史聚合码，其严重级别由具体场景决定。

CLI 使用 `rjc explain RJDnnnn`，Agent 使用 `dsl_explain(code="RJDnnnn")` 按需查询；常见修法也作为诊断的默认 hint 返回。源码诊断附行列；工程级错误和生成物冲突可能没有源码行列。

修改注册表或触发位置后运行 `npm --prefix dsl run diagnostics:generate`；`diagnostics:check` 检查文档漂移、未注册编码及严重级别。声明式语料测试验证实际输出，不断言消息措辞；内部不变量的覆盖例外必须在注册表说明。

| 编码 | 严重级别 | 含义 |
| --- | --- | --- |
| [RJD0001](#rjd0001) | error | 编译器内部问题 |
| [RJD1001](#rjd1001) | error | 块注释未闭合 |
| [RJD1002](#rjd1002) | error | 字符串未闭合 |
| [RJD1003](#rjd1003) | error | 颜色字面量无效 |
| [RJD1004](#rjd1004) | error | 无法识别字符 |
| [RJD1100](#rjd1100) | error | DSL 语法错误 |
| [RJD1200](#rjd1200) | error | TypeScript 语法错误 |
| [RJD1201](#rjd1201) | error | 超出 TypeScript 子集 |
| [RJD1500](#rjd1500) | error | 格式化不支持 TypeScript 子集 |
| [RJD1501](#rjd1501) | error | 格式化等价校验失败 |
| [RJD1502](#rjd1502) | error | 格式化期间源码变化 |
| [RJD2001](#rjd2001) | error | 名字与内置符号冲突 |
| [RJD2002](#rjd2002) | error | 重复定义 |
| [RJD2003](#rjd2003) | error | 引用未定义 |
| [RJD2004](#rjd2004) | error | 未知类型 |
| [RJD2005](#rjd2005) | error | 成员或调用形式错误 |
| [RJD2100](#rjd2100) | error | 类型不匹配 |
| [RJD2101](#rjd2101) | error | 复合赋值不适用 |
| [RJD2102](#rjd2102) | error | void 上下文返回值 |
| [RJD2103](#rjd2103) | error | 只读目标不可写 |
| [RJD2104](#rjd2104) | error | 赋值目标无效 |
| [RJD2105](#rjd2105) | error | 调用参数不匹配 |
| [RJD3001](#rjd3001) | error / warning | 单例声明数量不合法 |
| [RJD3002](#rjd3002) | error | 实体组件重复 |
| [RJD3003](#rjd3003) | error | 事件处理器重复 |
| [RJD3004](#rjd3004) | warning | 未知材质属性 |
| [RJD3005](#rjd3005) | error | 上下文不合法 |
| [RJD3006](#rjd3006) | warning | 有返回类型但没有 return |
| [RJD3007](#rjd3007) | error | 未知网格形状 |
| [RJD3008](#rjd3008) | error | 缺少网格参数 |
| [RJD3009](#rjd3009) | warning | 未知输入名 |
| [RJD3010](#rjd3010) | warning | 2d 刚体没有重力 |
| [RJD3011](#rjd3011) | error | 动作缺少当前实体 |
| [RJD3012](#rjd3012) | warning | 音频未声明 |
| [RJD3013](#rjd3013) | error / warning | 编译期常量或 UI 锚点不合法 |
| [RJD3014](#rjd3014) | warning | scatter 未放满 |
| [RJD3015](#rjd3015) | error | 动画声明冲突 |
| [RJD3016](#rjd3016) | error | 子实体层级成环 |
| [RJD3017](#rjd3017) | error | 层级或关键帧常量无效 |
| [RJD3018](#rjd3018) | warning | 动画名字不存在 |
| [RJD3019](#rjd3019) | error | 编译期展开超限 |
| [RJD3020](#rjd3020) | warning | 函数没有被调用 |
| [RJD3021](#rjd3021) | warning | 实体重复生成 |
| [RJD3022](#rjd3022) | warning | 初始实例的实心碰撞体重叠 |
| [RJD4000](#rjd4000) | error | 未知目标引擎 |
| [RJD4001](#rjd4001) | error | 缺少原生扩展实现 |
| [RJD4002](#rjd4002) | error | 生成物所有权冲突 |
| [RJD4003](#rjd4003) | error | 目标不支持该形状 |
| [RJD4004](#rjd4004) | warning | UE 资源要求或形状近似 |
| [RJD4005](#rjd4005) | error | UE 资产依赖不完整 |
| [RJD5001](#rjd5001) | error | 试玩时运行出错 |
| [RJD5002](#rjd5002) | error | 数值变为 NaN 或无穷 |
| [RJD5003](#rjd5003) | warning | 无操作开局即结束 |
| [RJD5004](#rjd5004) | warning | 输入对游戏没有影响 |
| [RJD5005](#rjd5005) | warning | 实体数量失控 |
| [RJD5006](#rjd5006) | warning | 实体飞出试玩范围 |
| [RJD5007](#rjd5007) | warning | 有输入时玩法中途停滞 |
| [RJD5008](#rjd5008) | error | 结算后数值状态变化 |
| [RJD5009](#rjd5009) | error | 同一种子重开后未恢复开局 |

## RJD0001

**含义：** 编译器内部问题

**严重级别：** error

**成因：** 检查器允许的结构无法由目标后端生成。

**修法：** 保留最小源码、目标和编译器版本并报告问题；不要改生成物。

**语料例外：** 内部不变量：合法用户源码不应触发；由后端专项测试覆盖。

**源码触发位置与消息表达式：**

- error · `dsl/src/gen/cocos.ts:128`

  ```typescript
  `内部编译问题：${m}`
  ```

- error · `dsl/src/gen/cpp.ts:233`

  ```typescript
  `内部编译问题：未知调用 ${fn}`
  ```

- error · `dsl/src/gen/gd.ts:218`

  ```typescript
  `内部编译问题：未知调用 ${fn}`
  ```

- error · `dsl/src/gen/web.ts:40`

  ```typescript
  `内部编译问题：${m}`
  ```


## RJD1001

**含义：** 块注释未闭合

**严重级别：** error

**成因：** /* 后没有对应的 */。

**修法：** 补上 */，检查是否把后续源码意外包含在注释中。

**源码触发位置与消息表达式：**

- error · `dsl/src/lex.ts:63`

  ```typescript
  "块注释未闭合"
  ```


## RJD1002

**含义：** 字符串未闭合

**严重级别：** error

**成因：** 字符串在换行或文件结束前没有匹配的引号。

**修法：** 补齐引号；字符串换行写成转义序列。

**源码触发位置与消息表达式：**

- error · `dsl/src/lex.ts:118`

  ```typescript
  "字符串未闭合"
  ```


## RJD1003

**含义：** 颜色字面量无效

**严重级别：** error

**成因：** # 后不是三位或六位十六进制颜色。

**修法：** 使用 #RGB 或 #RRGGBB，例如 #fff 或 #4f8cff。

**源码触发位置与消息表达式：**

- error · `dsl/src/lex.ts:131`

  ```typescript
  "无效的颜色字面量"
  ```


## RJD1004

**含义：** 无法识别字符

**严重级别：** error

**成因：** 源码包含 DSL 词法表以外的字符。

**修法：** 按行列删除或替换字符，检查全角标点；说明文字放在注释中。

**源码触发位置与消息表达式：**

- error · `dsl/src/lex.ts:141`

  ```typescript
  `无法识别的字符 ${JSON.stringify(ch)}`
  ```


## RJD1100

**含义：** DSL 语法错误

**严重级别：** error

**成因：** 声明、语句或表达式不符合 .rj 语法；该历史聚合码由解析器的多条恢复路径使用。

**修法：** 先修复最早的语法诊断，按消息补齐标点或使用指南中的合法声明，再重新检查。

**源码触发位置与消息表达式：**

- error · `dsl/src/parse.ts:59`

  ```typescript
  message
  ```


## RJD1200

**含义：** TypeScript 语法错误

**严重级别：** error

**成因：** TypeScript 解析器无法解析 .rj.ts 文本。

**修法：** 先修复 TypeScript 标点和声明语法，再检查受支持的子集。

**源码触发位置与消息表达式：**

- error · `dsl/src/typescript.ts:192`

  ```typescript
  ts.flattenDiagnosticMessageText(error.messageText, " ")
  ```


## RJD1201

**含义：** 超出 TypeScript 子集

**严重级别：** error

**成因：** 使用了任意 TypeScript 具备、但 .rj.ts 不支持的结构。

**修法：** 按 .rj.ts 指南改写为白名单声明和行为语句；编译器不会执行用户代码。

**源码触发位置与消息表达式：**

- error · `dsl/src/typescript.ts:16`

  ```typescript
  message
  ```


## RJD1500

**含义：** 格式化不支持 TypeScript 子集

**严重级别：** error

**成因：** rjc fmt 的输入是显式指定的 .rj.ts 文件。

**修法：** .rj.ts 使用通用 TypeScript 格式化工具；rjc fmt 用于 .rj 文件。

**源码触发位置与消息表达式：**

- error · `dsl/src/format.ts:68`

  ```typescript
  "格式化不支持 .rj.ts 源文件（TypeScript 子集请用通用 TS 格式化工具）"
  ```


## RJD1501

**含义：** 格式化等价校验失败

**严重级别：** error

**成因：** 格式化结果未保持可解析性、token/注释原文或 AST 等价；原文被保留。

**修法：** 保留最小输入并报告格式化器问题，不要用未校验结果覆盖源码。

**语料例外：** 格式化器内部不变量：正确实现不应由合法源码触发；源码边界回归验证等价契约。

**源码触发位置与消息表达式：**

- error · `dsl/src/format.ts:140`

  ```typescript
  "格式化结果未通过源码等价校验，已保留原文"
  ```


## RJD1502

**含义：** 格式化期间源码变化

**严重级别：** error

**成因：** 准备替换源码时，文件已被编辑或不再是普通文件。

**修法：** 保留当前文件，重新读取最新内容后再运行格式化。

**源码触发位置与消息表达式：**

- error · `dsl/src/source-output.ts:19`

  ```typescript
  "source changed while formatting"
  ```


## RJD2001

**含义：** 名字与内置符号冲突

**严重级别：** error

**成因：** 声明或局部变量占用了内置、保留名字。

**修法：** 为声明换名，并同步更新引用；不要重新声明 self、time、none 等内置符号。

**源码触发位置与消息表达式：**

- error · `dsl/src/check.ts:102`

  ```typescript
  `名字 ${name} 与内置符号冲突`
  ```

- error · `dsl/src/check.ts:479`

  ```typescript
  `名字 ${name} 与内置符号冲突`
  ```


## RJD2002

**含义：** 重复定义

**严重级别：** error

**成因：** 同一作用域、声明集合、枚举或实体中重复使用了名字。

**修法：** 删除重复定义或重命名；同目录多个源码文件共享顶层名字。

**源码触发位置与消息表达式：**

- error · `dsl/src/check.ts:107`

  ```typescript
  `重复定义 ${name}`
  ```

- error · `dsl/src/check.ts:170`

  ```typescript
  `重复的材质 ${decl.name}`
  ```

- error · `dsl/src/check.ts:174`

  ```typescript
  `重复的状态 ${decl.name}`
  ```

- error · `dsl/src/check.ts:181`

  ```typescript
  `重复的实体/预制体 ${decl.name}`
  ```

- error · `dsl/src/check.ts:188`

  ```typescript
  `重复的名字 ${decl.name}`
  ```

- error · `dsl/src/check.ts:193`

  ```typescript
  `枚举 ${decl.name} 的成员 ${m.name} 重复`
  ```

- error · `dsl/src/check.ts:214`

  ```typescript
  `重复的函数 ${decl.name}`
  ```

- error · `dsl/src/check.ts:222`

  ```typescript
  `重复的音频 ${decl.name}`
  ```

- error · `dsl/src/check.ts:264`

  ```typescript
  `重复的属性 ${item.name}`
  ```

- error · `dsl/src/check.ts:278`

  ```typescript
  `重复的动画 ${item.name}`
  ```

- error · `dsl/src/check.ts:427`

  ```typescript
  `重复的属性 ${c.name}`
  ```


## RJD2003

**含义：** 引用未定义

**严重级别：** error

**成因：** 名字、函数、材质、实体类型或生成目标无法在当前作用域找到。

**修法：** 检查拼写和作用域，先声明对应 state/prop/let、函数、材质或实体。

**源码触发位置与消息表达式：**

- error · `dsl/src/check.ts:337`

  ```typescript
  `camera follow 的目标 ${c.target} 未定义`
  ```

- error · `dsl/src/check.ts:400`

  ```typescript
  `spawn 的目标 ${s.entity} 未定义`
  ```

- error · `dsl/src/check.ts:424`

  ```typescript
  `child 的类型 ${c.entity} 未定义`
  ```

- error · `dsl/src/check.ts:519`

  ```typescript
  `碰撞类型 ${t} 未定义`
  ```

- error · `dsl/src/check.ts:537`

  ```typescript
  `材质 ${e.mesh.material} 未定义`
  ```

- error · `dsl/src/check.ts:670`

  ```typescript
  `未定义的名字 ${e.name}`
  ```

- error · `dsl/src/check.ts:769`

  ```typescript
  `未定义的名字 ${e.name}`
  ```

- error · `dsl/src/check.ts:814`

  ```typescript
  `未定义的函数 ${callee.name}`
  ```


## RJD2004

**含义：** 未知类型

**严重级别：** error

**成因：** 类型名既不是内置类型，也不是已声明实体或枚举。

**修法：** 使用 int/float/bool/string/vec2/vec3/color/entity，或已声明实体和枚举名。

**源码触发位置与消息表达式：**

- error · `dsl/src/check.ts:376`

  ```typescript
  `未知类型 ${name}`
  ```


## RJD2005

**含义：** 成员或调用形式错误

**严重级别：** error

**成因：** 成员不存在，或把类型、函数等符号当成普通值或可调用对象。

**修法：** 按消息核对成员表；枚举写成 类型.成员，函数带括号，调用仅使用白名单函数。

**源码触发位置与消息表达式：**

- error · `dsl/src/check.ts:695`

  ```typescript
  `枚举 ${en.name} 没有成员 ${e.name}`
  ```

- error · `dsl/src/check.ts:762`

  ```typescript
  `${e.name} 是枚举类型，要写成 ${e.name}.成员`
  ```

- error · `dsl/src/check.ts:766`

  ```typescript
  `${e.name} 是函数，须带括号调用`
  ```

- error · `dsl/src/check.ts:825`

  ```typescript
  `input 没有成员 ${callee.name}`
  ```

- error · `dsl/src/check.ts:830`

  ```typescript
  `只能调用 input.* 成员函数`
  ```

- error · `dsl/src/check.ts:835`

  ```typescript
  "此处不可调用"
  ```

- error · `dsl/src/check.ts:984`

  ```typescript
  `${objType} 没有成员 ${name}`
  ```


## RJD2100

**含义：** 类型不匹配

**严重级别：** error

**成因：** 初值、赋值、返回值、操作数或条件的类型不符合所在上下文。

**修法：** 按消息中的期望类型调整表达式；注意 vec2/vec3、枚举和普通字符串的区别。

**源码触发位置与消息表达式：**

- error · `dsl/src/check.ts:316`

  ```typescript
  `状态 ${s.name} 声明为 ${typeLabel(s.type)}，初始值是 ${typeLabel(t)}`
  ```

- error · `dsl/src/check.ts:565`

  ```typescript
  `属性 ${name} 声明为 ${typeLabel(p.type)}，初始值是 ${typeLabel(t)}`
  ```

- error · `dsl/src/check.ts:604`

  ```typescript
  `变量 ${s.name} 声明为 ${typeLabel(declared)}，初始值是 ${typeLabel(t)}`
  ```

- error · `dsl/src/check.ts:626`

  ```typescript
  `不能把 ${typeLabel(value)} 赋给 ${typeLabel(target)}`
  ```

- error · `dsl/src/check.ts:649`

  ```typescript
  `return 类型 ${typeLabel(t)} 与声明的 ${typeLabel(ret)} 不符`
  ```

- error · `dsl/src/check.ts:729`

  ```typescript
  `${what} 需要 ${spec}，实际是 ${typeLabel(actual)}`
  ```

- error · `dsl/src/check.ts:752`

  ```typescript
  `向量第 ${i + 1} 个分量需要数值，实际是 ${t}`
  ```

- error · `dsl/src/check.ts:781`

  ```typescript
  `不能对 ${t} 取${e.op === "-" ? "负" : "正"}`
  ```

- error · `dsl/src/check.ts:912`

  ```typescript
  `${op} 需要 bool，实际是 ${l} 与 ${r}`
  ```

- error · `dsl/src/check.ts:916`

  ```typescript
  `不能比较 ${typeLabel(l)} 与 ${typeLabel(r)}`
  ```

- error · `dsl/src/check.ts:921`

  ```typescript
  `${op} 需要数值，实际是 ${l} 与 ${r}`
  ```

- error · `dsl/src/check.ts:927`

  ```typescript
  `不能计算 ${l} + ${r}`
  ```

- error · `dsl/src/check.ts:932`

  ```typescript
  `不能计算 ${l} - ${r}`
  ```

- error · `dsl/src/check.ts:942`

  ```typescript
  `不能计算 ${l} ${op} ${r}`
  ```


## RJD2101

**含义：** 复合赋值不适用

**严重级别：** error

**成因：** +=、-= 等操作不能用于目标与值的类型组合。

**修法：** 改用支持该操作的数值或向量，必要时拆开计算并使用普通赋值。

**源码触发位置与消息表达式：**

- error · `dsl/src/check.ts:623`

  ```typescript
  `不能对 ${target} 做 ${s.op} ${value}`
  ```


## RJD2102

**含义：** void 上下文返回值

**严重级别：** error

**成因：** 没有返回值的函数或处理器使用了 return 表达式。

**修法：** 改为 return，或在允许的函数声明上补充正确返回类型。

**源码触发位置与消息表达式：**

- error · `dsl/src/check.ts:646`

  ```typescript
  "void 上下文不应返回值"
  ```


## RJD2103

**含义：** 只读目标不可写

**严重级别：** error

**成因：** 给枚举成员、内置只读成员或子实体引用本身赋值。

**修法：** 修改可写的 state/prop/let 或实体属性；不要替换只读引用。

**源码触发位置与消息表达式：**

- error · `dsl/src/check.ts:673`

  ```typescript
  `${e.name} 不可写`
  ```

- error · `dsl/src/check.ts:677`

  ```typescript
  `枚举成员 ${e.name} 不可写`
  ```

- error · `dsl/src/check.ts:681`

  ```typescript
  `${e.name} 不可写`
  ```


## RJD2104

**含义：** 赋值目标无效

**严重级别：** error

**成因：** 赋值左侧不是可写的名字或成员访问。

**修法：** 把值赋给变量或实体属性，不能赋给字面量、计算或函数调用。

**源码触发位置与消息表达式：**

- error · `dsl/src/check.ts:684`

  ```typescript
  "赋值目标必须是名字或成员"
  ```


## RJD2105

**含义：** 调用参数不匹配

**严重级别：** error

**成因：** 参数数量、参数类型或当前维度需要的向量与函数签名不符。

**修法：** 按消息中的函数签名调整实参个数和类型。

**源码触发位置与消息表达式：**

- error · `dsl/src/check.ts:867`

  ```typescript
  `${label} 参数不匹配：需要 ${want}，实际是 (${argTypes.join(", ")})`
  ```

- error · `dsl/src/check.ts:890`

  ```typescript
  "3d 游戏里 attach 的偏移要写成 vec3"
  ```


## RJD3001

**含义：** 单例声明数量不合法

**严重级别：** error / warning

**成因：** 历史聚合码：缺失或重复 game、重复 sky 为 error；多个 camera 为 warning，使用第一个。

**修法：** 每个工程恰好一个 game，sky 和 camera 各至多一个；检查同目录全部源码。

**源码触发位置与消息表达式：**

- error · `dsl/src/check.ts:166`

  ```typescript
  "重复的 game 声明，只保留第一个"
  ```

- error · `dsl/src/check.ts:203`

  ```typescript
  "重复的 sky 声明"
  ```

- error · `dsl/src/check.ts:298`

  ```typescript
  "缺少 game 声明"
  ```

- warning · `dsl/src/ir.ts:512`

  ```typescript
  "多个 camera 声明，只使用第一个"
  ```


## RJD3002

**含义：** 实体组件重复

**严重级别：** error

**成因：** 同一实体定义了多个 mesh、collider 或 rigidbody。

**修法：** 每类组件保留一个；多个可见部件使用 child 实体。

**源码触发位置与消息表达式：**

- error · `dsl/src/check.ts:252`

  ```typescript
  `${decl.name} 有多个 mesh`
  ```

- error · `dsl/src/check.ts:256`

  ```typescript
  `${decl.name} 有多个 collider`
  ```

- error · `dsl/src/check.ts:260`

  ```typescript
  `${decl.name} 有多个 rigidbody`
  ```


## RJD3003

**含义：** 事件处理器重复

**严重级别：** error

**成因：** 同一实体存在相同事件键的多个处理器。

**修法：** 合并相同事件的逻辑；不同碰撞类型可分别定义处理器。

**源码触发位置与消息表达式：**

- error · `dsl/src/check.ts:284`

  ```typescript
  `重复的处理器 on ${key}`
  ```


## RJD3004

**含义：** 未知材质属性

**严重级别：** warning

**成因：** 材质中使用了不支持的属性名，该属性不会生效。

**修法：** 检查属性拼写，使用 color/metallic/roughness/emission/emissiveColor/opacity/texture。

**源码触发位置与消息表达式：**

- warning · `dsl/src/check.ts:304`

  ```typescript
  `未知材质属性 ${p.name}`
  ```


## RJD3005

**含义：** 上下文不合法

**严重级别：** error

**成因：** 历史聚合码：camera follow 指向没有实例的 prefab，或 break/continue 不在 for 内。

**修法：** 相机跟随 entity；break/continue 放入 for 循环，或改写控制流。

**源码触发位置与消息表达式：**

- error · `dsl/src/check.ts:339`

  ```typescript
  `camera follow 的目标 ${c.target} 是 prefab`
  ```

- error · `dsl/src/check.ts:654`

  ```typescript
  `${s.kind} 只能在 for 内`
  ```


## RJD3006

**含义：** 有返回类型但没有 return

**严重级别：** warning

**成因：** 函数声明了返回类型，函数体却没有 return 语句。

**修法：** 补充返回相应类型的 return，或调整函数返回类型。

**源码触发位置与消息表达式：**

- warning · `dsl/src/check.ts:358`

  ```typescript
  `函数 ${f.name} 声明返回 ${f.ret} 但没有 return`
  ```


## RJD3007

**含义：** 未知网格形状

**严重级别：** error

**成因：** mesh 形状不在编译器支持的形状表中。

**修法：** 使用 box/sphere/capsule/cylinder/plane/cone/torus/model/sprite。

**源码触发位置与消息表达式：**

- error · `dsl/src/check.ts:529`

  ```typescript
  `未知形状 ${e.mesh.shape.shape}`
  ```


## RJD3008

**含义：** 缺少网格参数

**严重级别：** error

**成因：** 形状缺少必须的宽度、半径、路径等参数。

**修法：** 按消息补齐该形状的必需参数。

**源码触发位置与消息表达式：**

- error · `dsl/src/check.ts:532`

  ```typescript
  `${e.mesh.shape.shape} 缺少参数 ${req}`
  ```


## RJD3009

**含义：** 未知输入名

**严重级别：** warning

**成因：** on input 使用了预定义输入表之外的名字。

**修法：** 核对输入表与拼写，使用 jump/action/pause 等受支持输入。

**源码触发位置与消息表达式：**

- warning · `dsl/src/check.ts:550`

  ```typescript
  `未知输入 ${h.event.input}`
  ```


## RJD3010

**含义：** 2d 刚体没有重力

**严重级别：** warning

**成因：** 2d 游戏声明了 rigidbody；它只影响碰撞阻挡，不提供重力。

**修法：** 需要平台跳跃时在逻辑中实现竖直速度和落地规则，或选择 3d 游戏。

**源码触发位置与消息表达式：**

- warning · `dsl/src/check.ts:556`

  ```typescript
  "2d 游戏没有重力，rigidbody 仅影响碰撞阻挡"
  ```


## RJD3011

**含义：** 动作缺少当前实体

**严重级别：** error

**成因：** 在实体处理器以外调用了隐式作用于 self 的动作。

**修法：** 把动作放到 entity 的处理器中；支持显式实体参数的动作传入目标实体。

**源码触发位置与消息表达式：**

- error · `dsl/src/check.ts:875`

  ```typescript
  `${callee.name} 只能在实体处理器里使用（作用于 self）`
  ```


## RJD3012

**含义：** 音频未声明

**严重级别：** warning

**成因：** play 的字面量名字没有对应 audio 声明。

**修法：** 先声明 audio 名 "assets/声音.wav"，并检查播放名字与资产路径。

**源码触发位置与消息表达式：**

- warning · `dsl/src/check.ts:898`

  ```typescript
  `音频 ${name} 未声明`
  ```


## RJD3013

**含义：** 编译期常量或 UI 锚点不合法

**严重级别：** error / warning

**成因：** 历史聚合码：repeat/scatter 参数非常量为 error；网格参数非常量或 UI 锚点无效为 warning，使用回退值。

**修法：** repeat/scatter/网格参数使用常量；运行时计算放到处理器；UI 使用预设锚点或常量坐标。

**源码触发位置与消息表达式：**

- warning · `dsl/src/ir.ts:184`

  ```typescript
  `${shape.shape} 参数 ${name} 不是常量，按 0 处理`
  ```

- error · `dsl/src/ir.ts:438`

  ```typescript
  "repeat 的区间需要常量"
  ```

- error · `dsl/src/ir.ts:464`

  ```typescript
  "scatter 需要常量数量与 box(最小角, 最大角) 常量区域"
  ```

- warning · `dsl/src/ir.ts:607`

  ```typescript
  "ui at 需要锚点名或常量 (x, y)"
  ```


## RJD3014

**含义：** scatter 未放满

**严重级别：** warning

**成因：** 区域或 avoid 约束使确定性散布无法放下请求的全部实例。

**修法：** 扩大散布区域、减少数量或减小避让距离。

**源码触发位置与消息表达式：**

- warning · `dsl/src/ir.ts:497`

  ```typescript
  `scatter 只放下了 ${made}/${placed} 个 ${s.entity}（avoid 约束过紧或区域过小）`
  ```


## RJD3015

**含义：** 动画声明冲突

**严重级别：** error

**成因：** 动画没有关键帧，同时指定 loop/pingpong，或同一关键帧重复写轨道。

**修法：** 保留至少一个 key，loop/pingpong 二选一，同一关键帧每条轨道只写一次。

**源码触发位置与消息表达式：**

- error · `dsl/src/check.ts:460`

  ```typescript
  `动画 ${a.name} 不能同时是 loop 和 pingpong`
  ```

- error · `dsl/src/check.ts:462`

  ```typescript
  `动画 ${a.name} 没有关键帧`
  ```

- error · `dsl/src/check.ts:467`

  ```typescript
  `同一关键帧里 ${tr.name} 重复`
  ```


## RJD3016

**含义：** 子实体层级成环

**严重级别：** error

**成因：** child 直接或间接包含了自己的父类型。

**修法：** 按诊断中的环路径移除循环引用，让子实体类型构成无环层级。

**源码触发位置与消息表达式：**

- error · `dsl/src/check.ts:445`

  ```typescript
  `child 声明成环：${loop}`
  ```


## RJD3017

**含义：** 层级或关键帧常量无效

**严重级别：** error

**成因：** 子实体变换或关键帧轨道非常量、向量维度错误，或时间为负/重复。

**修法：** 按轨道使用常量数值、颜色或正确维度的向量，关键帧时间非负且不重复。

**源码触发位置与消息表达式：**

- error · `dsl/src/ir.ts:261`

  ```typescript
  `${what} 需要常量`
  ```

- error · `dsl/src/ir.ts:264`

  ```typescript
  `${what} 的分量个数不对`
  ```

- error · `dsl/src/ir.ts:290`

  ```typescript
  "关键帧时间需要非负常量（秒）"
  ```

- error · `dsl/src/ir.ts:294`

  ```typescript
  `动画 ${a.name} 有两个 ${time} 秒的关键帧`
  ```

- error · `dsl/src/ir.ts:307`

  ```typescript
  `${what} 需要常量颜色`
  ```


## RJD3018

**含义：** 动画名字不存在

**严重级别：** warning

**成因：** 动作引用的字面量名字没有出现在目标实体的 anim 声明中。

**修法：** 按诊断中的已声明动画列表修正名字，或补充对应 anim。

**源码触发位置与消息表达式：**

- warning · `dsl/src/check.ts:884`

  ```typescript
  `${info.name} 没有动画 ${nameArg.value}`
  ```


## RJD3019

**含义：** 编译期展开超限

**严重级别：** error

**成因：** repeat 展开超过 5000 个实例。

**修法：** 缩小区间；需要动态生成时使用处理器内的 for 和 spawn()。

**源码触发位置与消息表达式：**

- error · `dsl/src/ir.ts:451`

  ```typescript
  `repeat 展开超过 ${REPEAT_LIMIT} 个实例`
  ```


## RJD3020

**含义：** 函数没有被调用

**严重级别：** warning

**成因：** 普通 fn 只在被调用时执行；声明了却没有任何处理器、函数、when 或按钮调用它。

**修法：** 每帧逻辑写进实体的 on update，胜负写成 when 条件 { end(win, "…") }，或在需要的地方调用该函数；用不到就删除。

**源码触发位置与消息表达式：**

- warning · `dsl/src/check.ts:366`

  ```typescript
  `函数 ${f.name} 没有被调用`
  ```


## RJD3021

**含义：** 实体重复生成

**严重级别：** warning

**成因：** 实体声明里的 at 已自动生成一个实例，又在同一位置 spawn 了同一实体，运行时会有两个重叠的实例。

**修法：** 删除多余的 spawn；需要多个实例时放在不同位置。

**源码触发位置与消息表达式：**

- warning · `dsl/src/check.ts:407`

  ```typescript
  `${s.entity} 在实体里已写 at，这里又在同一位置 spawn，会生成两个重叠的实例`
  ```


## RJD3022

**含义：** 初始实例的实心碰撞体重叠

**严重级别：** warning

**成因：** 两个位置为常量的初始实例都有非 trigger 碰撞体且互相重叠；运行第一帧会沿穿透最小的轴推开其中一个。省略 collider 时按网格生成实心碰撞体，大块装饰最容易触发。

**修法：** 纯装饰写 collider none，只需触发事件写 collider … trigger；需要互相阻挡时把初始位置错开。

**源码触发位置与消息表达式：**

- warning · `dsl/src/ir.ts:650`

  ```typescript
  `${pair} 的初始位置重叠，都是实心碰撞体，第一帧会把其中一个推开`
  ```


## RJD4000

**含义：** 未知目标引擎

**严重级别：** error

**成因：** 编译目标不在当前能力清单中。

**修法：** 使用 web/godot/cocos/unreal，或先运行 rjc capabilities 查询。

**源码触发位置与消息表达式：**

- error · `dsl/src/api.ts:49`

  ```typescript
  `未知目标 ${target}（当前支持：${TARGETS.join("/")}）`
  ```


## RJD4001

**含义：** 缺少原生扩展实现

**严重级别：** error

**成因：** extern fn 没有当前目标所需的 native 实现。

**修法：** 在 native/<目标>/ 下提供同名函数实现，或删除该 extern；各目标分别提供实现。

**源码触发位置与消息表达式：**

- error · `dsl/src/gen/cocos.ts:103`

  ```typescript
  `extern fn ${fn} 缺少 cocos 实现`
  ```

- error · `dsl/src/gen/godot.ts:58`

  ```typescript
  `extern fn ${fn} 缺少 godot 实现`
  ```

- error · `dsl/src/gen/ue.ts:35`

  ```typescript
  `extern fn ${fn} 缺少 unreal 实现`
  ```

- error · `dsl/src/gen/web.ts:25`

  ```typescript
  `extern fn ${fn} 缺少 web 实现`
  ```


## RJD4002

**含义：** 生成物所有权冲突

**严重级别：** error

**成因：** 已管理生成文件被修改或删除，或新生成路径已有内容不同的未管理文件。

**修法：** 备份并检查冲突文件；恢复原生成物或导出到新目录。只删除清单记录仍会遇到未管理文件冲突。

**源码触发位置与消息表达式：**

- error · `dsl/src/output.ts:34`

  ```typescript
  `generated file changed: ${name}`
  ```

- error · `dsl/src/output.ts:40`

  ```typescript
  `refusing to overwrite unmanaged file: ${name}`
  ```


## RJD4003

**含义：** 目标不支持该形状

**严重级别：** error

**成因：** Cocos 3d 的 sprite，或 UE 的 torus/sprite 无法由当前后端生成。

**修法：** 替换为目标支持的形状，或选择支持该能力的导出目标。

**源码触发位置与消息表达式：**

- error · `dsl/src/gen/cocos.ts:110`

  ```typescript
  `cocos 后端的 3d 场景暂不支持 sprite（实体 ${e.name}）`
  ```

- error · `dsl/src/gen/ue.ts:42`

  ```typescript
  `unreal 后端暂不支持 torus 网格（实体 ${e.name}）`
  ```

- error · `dsl/src/gen/ue.ts:46`

  ```typescript
  `unreal 后端暂不支持 sprite（实体 ${e.name}）`
  ```


## RJD4004

**含义：** UE 资源要求或形状近似

**严重级别：** warning

**成因：** UE model 依赖 /Game/Imported/ 资源；不等径 cylinder 使用等径基本圆柱。贴图材质已不属于此降级。

**修法：** 确认模型及依赖成功导入；要求精确锥台时使用模型资源。

**源码触发位置与消息表达式：**

- warning · `dsl/src/gen/ue.ts:50`

  ```typescript
  `实体 ${e.name} 的 model 在 UE 里按 /Game/Imported/ 资源路径加载`
  ```

- warning · `dsl/src/gen/ue.ts:57`

  ```typescript
  `实体 ${e.name} 的 cylinder 上下不等径，UE 基本圆柱按等径渲染`
  ```


## RJD4005

**含义：** UE 资产依赖不完整

**严重级别：** error

**成因：** 模型、音频、贴图或 glTF 依赖缺失、越界、远程引用或无法解析。

**修法：** 将全部依赖保存到工程 assets/ 内，修正源码路径和模型本地依赖后重新导出。

**源码触发位置与消息表达式：**

- error · `dsl/src/unreal-assets.ts:18`

  ```typescript
  message
  ```


## RJD5001

**含义：** 试玩时运行出错

**严重级别：** error

**成因：** 无头试玩执行处理器、函数或按钮时抛出异常，这一帧的逻辑中断。常见原因是读取值为 none 的实体引用（尚未赋值或已清空的 entity 变量、未挂接时的 parent），或函数无终止地递归。

**修法：** 按行号检查该语句：读取实体引用前先判断（如 `if target != none { … }`、`if attached { … }`），递归函数补上终止条件。

**源码触发位置与消息表达式：**

- error · `dsl/src/bots.ts:521`

  ```typescript
  `${when}出错：${e?.name ?? "Error"}: ${e?.message ?? String(error)}`
  ```


## RJD5002

**含义：** 数值变为 NaN 或无穷

**严重级别：** error

**成因：** 试玩中实体的位置、旋转、缩放、属性或全局状态变成了 NaN / Infinity，之后的移动、碰撞和显示都会失效。常见原因是除以 0、sqrt 负数，或把这样的结果再传给 move/moveTo。

**修法：** 在除法和开方前检查分母或参数，例如 `if count > 0 { avg = total / count }`；消息里的字段是最先出问题的位置。

**源码触发位置与消息表达式：**

- error · `dsl/src/bots.ts:249`

  ```typescript
  `全局状态 ${name} 变为 ${show(value)}（${where}）`
  ```

- error · `dsl/src/bots.ts:258`

  ```typescript
  `实体 ${e.type} 的 ${field} 变为 ${show(value)}（${where}）`
  ```


## RJD5003

**含义：** 无操作开局即结束

**严重级别：** warning

**成因：** 完全不操作时，游戏在开局 1 秒内就结束了，通常是胜负条件一开始就成立（如 `when score >= 0`），或相关 state 的初值写错。

**修法：** 检查 when 条件和相关 state 的初值；如果确实是设计（例如极短的开局倒计时），可以忽略。

**源码触发位置与消息表达式：**

- warning · `dsl/src/bots.ts:156`

  ```typescript
  `不做任何操作，第 ${frame} 帧（${snap.t.toFixed(2)} 秒）就以「${snap.result === "win" ? "胜利" : "失败"}」结束：${snap.msg || "（无结算文字）"}`
  ```


## RJD5004

**含义：** 输入对游戏没有影响

**严重级别：** warning

**成因：** 机器人按方向、跳跃、动作、点按并点击界面按钮，结果与完全不操作的那一局逐帧相同：输入没有改变任何实体或状态。

**修法：** 确认读取输入的处理器属于实际出场的实体（prefab 要 spawn 才会出现），速度等属性不为 0，移动写在 on update 里。

**源码触发位置与消息表达式：**

- warning · `dsl/src/bots.ts:182`

  ```typescript
  "方向、跳跃、动作、点按和界面按钮都没有改变任何实体或状态：每一局都与不操作时逐帧相同"
  ```


## RJD5005

**含义：** 实体数量失控

**严重级别：** warning

**成因：** 试玩中同时存活的实体超过上限，通常是在 on update 或 on timer 里 spawn 却从不 destroy。

**修法：** 给生成加数量上限或冷却时间，离开场地或超时的实体及时 destroy。

**源码触发位置与消息表达式：**

- warning · `dsl/src/bots.ts:265`

  ```typescript
  `同时存活的实体从开局的 ${limit.opening} 个增加到 ${snap.E.length} 个，其中 ${type} 有 ${count} 个（${where}），该局提前结束`
  ```


## RJD5006

**含义：** 实体飞出试玩范围

**严重级别：** warning

**成因：** 实体坐标远离开场布局，或可操控的 3D 实体跌过运行时的清理线。

**修法：** 检查移动单位、速度、地板与碰撞体。长距离旅行或主动传送的玩法可按设计核对这条提示。

**源码触发位置与消息表达式：**

- warning · `dsl/src/bots.ts:112`

  ```typescript
  `${type} 在 ${strategy} 策略、种子 ${gameSeed} 跌至 y=${round(y)}，触发 3D 场地的 -80 米清理线`
  ```

- warning · `dsl/src/bots.ts:253`

  ```typescript
  `实体 ${e.type} 的 ${"xyz"[axis]}=${round(e.p[axis]!)} 超出开场布局的试玩警戒范围 [${round(bounds.min[axis]!)}, ${round(bounds.max[axis]!)}]（${where}）`
  ```


## RJD5007

**含义：** 有输入时玩法中途停滞

**严重级别：** warning

**成因：** 寻找目标策略在所有种子中都曾改变游戏，随后持续输入至少五秒，状态与实体一直停在同一帧。

**修法：** 检查阶段切换、移动条件、目标和阻挡物。若玩法有意等待定时器或特定输入，可用该操作在浏览器里复核。

**源码触发位置与消息表达式：**

- warning · `dsl/src/bots.ts:184`

  ```typescript
  `寻找目标策略在所有种子中均中途停滞，种子 ${firstStall.seed} 的状态与实体已连续 ${round(firstStall.seconds)} 秒没有变化`
  ```


## RJD5008

**含义：** 结算后数值状态变化

**严重级别：** error

**成因：** 调用 end() 后，到本帧结束或随后的输入帧，分数等数值状态发生了变化。

**修法：** 将最后一次计分放在 end() 之前，并保护同帧的后续处理器，避免重复结算。

**源码触发位置与消息表达式：**

- error · `dsl/src/bots.ts:196`

  ```typescript
  `结算后数值状态 ${key} 从 ${frozen[key]} 变为 ${snap.S[key]}（${strategy} 策略、种子 ${seed}）`
  ```


## RJD5009

**含义：** 同一种子重开后未恢复开局

**严重级别：** error

**成因：** 重开后的时间、阶段、状态或初始实体与相同种子的第 0 帧不同。

**修法：** 按提示检查状态初值、初始实体和重开逻辑，并用相同种子复查。

**源码触发位置与消息表达式：**

- error · `dsl/src/bots.ts:216`

  ```typescript
  `同一种子重开后，${field} 与第 0 帧不一致（${strategy} 策略、种子 ${seed}）`
  ```
