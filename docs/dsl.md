# 游戏 DSL / TypeScript 子集试点

导出目标与验证状态见[自动生成的能力参考](build-capabilities.md)；编译警告、资产依赖与 UE 自动导入流程见[DSL 交付说明](dsl-delivery.md)。

`.rj` 自定义语法与 `.rj.ts` TypeScript 子集共享 AST、检查器和 IR，后端有 Web、Godot 4、Cocos Creator 和 Unreal Engine。它们分别生成 JavaScript、GDScript、TypeScript 和 C++ 工程，不解释源语言：实体处理器编译为目标语言的函数，标准库作为支持源码随工程导出。

已完成方案的第 0 阶段（真实模型试点）、第 2 阶段（Godot 后端与跨引擎一致性）和第 4 阶段的 Cocos / UE 后端。第 1 阶段的 source map、`rjc fmt` 格式化器与 Monaco 编辑器已完成，见下文对应小节与[第 1 阶段验收记录](evidence/dsl-stage1-20261116.md)；v1 语言补齐了枚举、编译期 repeat、子实体层级、关键帧动画与 attach/detach，见「v1 语言：枚举、repeat、层级与动画」。Unity 后端和动画状态机尚未实现。后续阶段依据下述真实模型试点的费用和试玩结果推进，不用手写样例的 token 长度代替实测。

2026-11-16 五题三组试点中，DSL 的估算费用比 Web 低 53.3%，在两组都通过的三题上低 52.3%。原判定器下 DSL 试玩 5/5、Web 和 TS 均为 3/5。Web 两题仅在手机摇杆场景失败，当时它需自行实现 DSL 已提供的输入和检查接口。DSL 作为主线的成功率前提有待同等运行库条件下的配对重测。DSL 首次检查为 2/5。完整条件、费用、回归结果与限制见[验收记录](evidence/dsl-stage0-20261116.md)。

同日完成 Godot 后端：同一份 `.rj` 不经模型直接导出 Godot 4 工程，三个用例在 Godot 4.7.2 中与 Web 产物逐帧比对逻辑轨迹，各 500 帧一致。范围与限制见 [Godot 导出验收记录](evidence/dsl-godot-20261116.md)。v1 语言补齐后又加了层级与动画两个用例，五个用例同样各 500 帧一致。

## 编译与创作

```powershell
npm --prefix dsl ci
npm --prefix dsl test
npm --prefix dsl run typecheck
npm --prefix dsl run build
node dsl/dist/rjc.mjs check 路径
node dsl/dist/rjc.mjs build 路径 --target web      # 或 --target godot
node dsl/dist/rjc.mjs outline 路径
node dsl/dist/rjc.mjs trace 路径 --out web.json --script-out script.json
node dsl/dist/rjc.mjs compare web.json godot.json
```

开发环境使用 Node 24+ 直接运行 TypeScript；单文件 CLI 面向 Node 18+。TypeScript 解析库打进约 9.6 MB 的 rjc.mjs，用户机器无需安装 npm 依赖。自定义语法使用递归下降解析器，没有引入 Chevrotain。浏览器侧 `src/api.ts` 默认只导入自定义语法，TS 入口显式提供 `parseTypeScript`；当前未接入浏览器编辑器。

两个前端都编译为同一条流水线：

```text
.rj → lex / parse ────────────┐
.rj.ts → TypeScript AST 降低 ─┴→ 共享 AST → 名称 / 类型检查 → IR ─┬→ Web 源码（JS）
                                                                 └→ Godot 工程（GDScript）
```

TS 子集只接受白名单声明和行为语句，不运行用户源代码，也不等同于任意 TypeScript。静态语义由共享检查器验证，不调用完整 tsc 程序类型检查。两种语法均可拆为多个根目录源文件，共享声明名字；每个工程恰好一个 game。权威语法参考：

- [自定义 DSL](../core/ruojing/engines/guides/dsl.md)，包含完整可编译示例。
- [TypeScript 子集](../core/ruojing/engines/guides/dsl-ts.md)，使用 class、方法、声明函数及 mul(vector,scalar)。

坐标为右手系、Y 向上、米制、角度制；2D 使用 xy。scatter 在编译期按固定种子展开；运行时 rand/randi 平时使用引擎随机数，轨迹验证时切到固定种子。诊断 RJD0xxx 为内部问题，1xxx 为词法/语法与格式化，2xxx 为名称/类型，3xxx 为语义/IR，4xxx 为目标能力与交付，5xxx 为 `rjc bots` 无头试玩发现的运行期问题。源码诊断带行列；工程级和生成物冲突诊断可能没有源码位置。各编码的成因和修法见[诊断参考](diagnostics.md)。

语言放宽与诊断提示依据真实模型运行中出现过的写法（`dsl/tests/authoring-hints.test.ts`）。没有歧义的写法直接接受：`game collect-three 2d` 中紧挨着的连字符属于游戏名（游戏名只作标题，各后端本来就转成合法标识符）；move/moveTo/impulse/spin/face 的向量参数可直接写分量，`spin(0, 90, 0)` 在检查阶段改写为 `spin((0, 90, 0))`，四个目标的行为代码逐字节相同；`tag "hero"` 等同 `tag hero`；`light directional` / `light dir` 等同 `light sun`。有歧义或语义错误的写法给出可照抄的改法：名字、成员、材质、输入写错时，只有唯一且足够接近的候选才提示「是不是 X」；其他语言的写法（`elif`、`Math.max`、`print`、`this`、`number`、`Vector3` 等）直接给出 .rj 写法；`dt`、`time` 的误用说明在哪里可读、如何改名；spawn 一个 material 时说明要先声明带 `collider none` 的装饰实体；ui 里写 `if` 时说明结算界面由 `end()` 自动提供。实参自身已报错时不再追加参数不匹配；给 `time` 赋值时只报这一条，值里的错误不再另报。

另有三条警告针对能编译、但玩起来会出问题的写法：RJD3020 普通 fn 没有被任何地方调用（模型常把胜负判断写进从不调用的函数，游戏永远结束不了）；RJD3021 实体里写了 `at` 又在同一位置 spawn，会有两个重叠实例；RJD3022 两个初始实例的实心碰撞体重叠，运行第一帧会沿穿透最小的轴推开其中一个。省略 collider 时按网格生成实心碰撞体，所以大块装饰地面最容易触发，实测可把玩家推离金币所在的行，导致无法得分。RJD3022 只检查位置为常量的根实例，与运行时 `halfOf` 使用同一套碰撞体尺寸公式，边界相接不算重叠。

用真实运行中模型第一次写出的源码离线重放（冻结的旧编译器 vs 当前编译器，只看首次检查，不重新调用模型）：第 0、1 阶段正式 6 次由 2/6 变为 5/6，4 次失败中有 3 次只因连字符游戏名；连同 v1 与预跑共 8 次由 3/8 变为 6/8。剩下的两份（第 1 阶段 spawn 了 material、预跑自己维护 time 并在 ui 里写 if）是真实的语义错误，编译器不替作者猜意图；它们原样保存在 `dsl/test-data/model-drafts/`，各配一份只按第一次检查的提示修改的 `.fixed.rj`。`tests/model-drafts.test.ts` 断言第一次检查报出全部问题且每条都带提示，改一轮后零错误零警告，并在 Node 里按真实输入试玩到胜利、重开后复位。这些规则是依据同一批样本加的，重放结果偏乐观；能否降低修复轮数和费用，需要重新跑真实模型对照确认。

## Source map、格式化与编辑器

- Web、Godot、Cocos 分别生成 `main.js.map`、`main.gd.map`、`main.ts.map`；UE 为逻辑文件 `RjGame.cpp` 与数据文件 `RjGameData.cpp` 分别生成 `.map`。Source Map v3 行级映射将处理器、用户函数、按钮和胜负条件中的语句指回 `.rj` / `.rj.ts`；模板与支持库不映射。生成代码的 `Source` 注释也标明来源，插入注释时同步调整映射行号。`.map` 作为普通生成物进入 `.rj-generated.json` 偏离检测。
- `Engine.map_locations` 把浏览器、Godot、Cocos 和 UE 日志中的生成文件位置改写回源行列；支持 UE 的 `RjGame.cpp(行,列)`、`RjGameData.cpp(行,列)` 等 MSVC 格式。浏览器冒烟、`read_runtime_errors`、`play_game`、DSL 校验与导出构建失败日志使用这层映射；未映射位置与非 DSL 引擎保持原样。引擎 IDE 不会仅凭这些 `.map` 自动提供 DSL 断点调试。
- `rjc fmt <文件.rj|工程目录> [--write]`：token 流格式化，按括号深度两空格缩进、保留换行与注释、连续空行折叠为一、去除 token 外的行尾空白、规范运算符与逗号间距、文件以单个换行结尾。输出必须重新解析成功、AST 等价，且 token 与注释原文逐项一致，否则以 RJD1501 拒绝并保留原文。语法或词法有误同样拒绝；`.rj.ts` 不支持（用通用 TS 格式化工具）。不加 `--write` 只报告 `changed`；写回使用同目录唯一临时文件，写完后替换原文件，并以 RJD1502 拒绝覆盖格式化期间发生的源码修改。
- 工程页打开 `.rj` / `.rj.ts` 用 Monaco（懒加载，独立 chunk）：`ruojing-dsl` Monarch 高亮与补全、约 300ms 防抖的实时诊断（marker 带 RJD 码与提示，检查当前缓冲区 + 同目录其他 .rj）、Shift+Alt+F 或标题栏「格式化」；`.rj.ts` 用内置 TypeScript 高亮、无实时诊断。Monaco 加载失败自动退回纯文本编辑。

## v1 语言：枚举、repeat、层级与动画

语法写法以两份指南为准（[.rj](../core/ruojing/engines/guides/dsl.md)、[.rj.ts](../core/ruojing/engines/guides/dsl-ts.md)）。这里记录语义和实现上的取舍：

- **枚举**是编译期常量。成员在生成物里是字符串（`"chase"`），枚举名本身不进运行时；没写初值的枚举 state 取第一个成员。类型不匹配按作者写的类型名报错，如「不能把 Other 赋给 Phase」。
- **repeat** 在 IR 阶段展开，循环变量换成整数字面量后再求位置：全是常量时直接得到坐标，引用了 state 时留到运行时求值。区间必须是常量（RJD3013），展开超过 5000 个实例报 RJD3019。每一轮的 scatter 各用一个种子，否则每轮撒出的位置完全相同。
- **子实体**随父实体一起生成，世界变换每帧由父实体的位置、旋转、缩放推出；相对位置按父实体的缩放放大。同一棵树里的碰撞体互不阻挡、互不触发事件（炮塔不会顶开自己的车身）；子实体的碰撞体碰到别的实体照常触发事件，但只有根实体参与阻挡。父实体销毁时，子孙在同一帧一并销毁。成环（RJD3016）和非常量的相对变换（RJD3017）在编译期拒绝。
- **关键帧动画**的轨道数据在编译期排好序写进数据表。position/rotation 按增量叠加到实体当前变换上（挂接的子实体叠加到 offset），所以动画可以和 `move` 同时生效，重播也不会跳回起点；scale 是出生缩放的倍数；color 替换显示颜色，重开后复位。`ease` 用 smoothstep。动画名是字面量且目标实体类型已知时，写错名字给警告 RJD3018（附已声明的名字）；类型为 `entity` 时不核对，运行时找不到该动画则什么也不做。
- **attach / detach** 只改位置关系：不给偏移时子实体留在当前世界位置，偏移取当时的相对位置；挂到自己或自己的子孙上会被忽略。detach 后实体留在原地，不再跟随。
- **实体引用**可以为 `none`（`.rj.ts` 写 `null`）；`parent`、`attached` 只读，`offset` 可写。名为 offset 的 prop 优先于内置成员。

`.rj.ts` 子集用类字段 `child(...)`、`anim(...)` / `key(...)`、`enum` 和顶层 `for` 表达同样的结构，两种语法在四个目标上的行为代码逐字节一致；比较时只排除携带来源信息的 source map 与 `Source` 注释。各后端分别实现层级与动画运行时，Godot 一侧是 64 位浮点逐函数移植；`test-data/trace-anim.rj` 与 `trace-tree.rj` 在真实 Godot 中与 Web 逐帧比对。

## 项目工作流

项目引擎选 `dsl`，对应 `dsl_engineer`。`dsl_outline` 返回结构大纲，`.rj` 里的数值字面量属性和状态初值带当前值（`prop speed = 6`、`state lives: int = 3`），表达式、非数值和 `.rj.ts` 的属性与状态标 `[文本编辑]`；`dsl_check` 检查源码；`engine_validate` 重新编译并检查生成物，`engine_run` 编译后复用真实浏览器冒烟。`play_game` 默认入口为 `export/web/index.html`，桌面与手机操作均通过现有试玩链路保存证据。`engine_export` 支持 `web`、`godot`、`cocos`、`unreal`，分别输出 build/ 下的同名 ZIP；创作页导出菜单提供这四个目标。其他目标明确返回未实现。

实验开关 `agent.dsl_headless_bots` 默认关闭。启用后，`engine_run` 在浏览器冒烟通过后执行 `rjc bots`，摘要写入 `details.bots`。直接调用 `play_game` 试玩 DSL 默认网页时，打开浏览器前也会执行预检。RJD5001、5002、5008、5009 会返回 `DSL_BOTS_FAILED`。警告随结果返回，工具故障注明「未作判断」后继续。冻结网页沿用已有的只读验证流程。

打包编译器为预检记录 `evidence.files`，包含本次读取的各 DSL 源文件和源码文本的 SHA-256。文件清单、源码、编译器、Node 版本和试玩参数共同决定 `evidence.key`。服务进程内，相同指纹可复用未截断的结果，命中时标记 `reused`。只改贴图可跳过无头对局。浏览器证据按当前工程版本核验。

实验开关 `agent.dsl_check_source_context` 默认关闭。打开后，这四个检查因 RJD 错误失败时，回执可附上出错行上下各 3 行，并将对应文件的当前版本登记为已读取。片段足以确定修改时，可直接调用 `edit_file`，将去掉行号的原文作为 `old`。需要片段外的实现时，用 `read_file` 补读相关行。如果文件在编辑前又被改动，版本校验会要求重读并合并。只有检查和读取片段期间版本一致、有源码行号且片段能完整放入回执的文件才会登记。对照方法见下文「第 0 阶段」。

启用 `agent.dsl_check_full_source` 时，诊断可以在字符预算内附上短文件全文。另一个独立开关 `agent.dsl_deduplicate_source` 默认关闭。开启后，如果同批只读工具里的 `read_file` 已显示诊断引用的相同文件、版本和源码行，模型会在诊断中看到一个较短的行号引用。部分重叠时保留其余行。执行日志保留原始诊断及每个调用的 ID。后续轮次的读取仍可照常获取源码。

Agent 的文件读取、列举和搜索隐藏 export/，源码写接口拒绝修改 export/。编译器在 `.rj-generated.json` 保存输出摘要，重建前逐一核对；被改动的生成文件或将被覆盖的非托管文件会阻止整次写入。成功重建移除过期的托管文件。CLI 会复制 assets/ 和对应的 native/web/、native/godot/、native/cocos/、native/unreal/；`extern fn` 必须有该目标的同名实现，否则返回 RJD4001。原始 native/ 文件是维护入口，导出副本也受改动保护。

`source_revision` 排除 DSL 的 export/，因此正常编译不会被误认为并发修改源码；试玩和交付证据绑定源码加被试玩的 `export/web`，Web 输出变化会使旧证据失效。其他引擎的导出目录不参与这项修订：导出 Godot 工程不会让已有的 Web 试玩证据作废，它的正确性由下节的运行与轨迹比对单独证明。

## 无头试玩（rjc bots）

`node dsl/dist/rjc.mjs bots <工程目录> [--runs 6] [--seconds 30] [--seed 1] [--budget-ms 20000]` 在 Node 里执行编译出的 Web 逻辑（与 `rjc trace` 同一套空壳页面和固定步长），每个随机种子用三种输入策略各玩一局，结果以 JSON 写到 stdout，有 error 级诊断时退出码为 1。不开浏览器、不调用模型；渲染、真实输入设备和模型资源加载不在范围内。含 `extern fn` 或读取 `modelPlaying` 的工程返回 `skipped`，原因同 `rjc trace`。借鉴 KBEngine bots 进程「批量假客户端按脚本游玩」的思路，只参考设计，未复制代码。

- **不操作**（idle）：什么也不按，作为比较基线。
- **随机**（random）：每 15–45 帧换一个方向，随机按跳跃/动作、点按屏幕、点界面按钮。含 `restart()` 或 `end()` 的按钮不点。
- **寻找目标**（seek）：从源码推断角色。读取 `input.*` 的实体是玩家，与玩家有碰撞处理的实体是目标；处理器里判负、让判负条件读到的 state 减少或销毁玩家的，算作危险。追踪会跟进用户函数调用。策略朝最近的目标走、绕开危险；1.5 秒没接近就换目标并随机绕行。方向先按 `move(input.axis2("move") * 速度)` 换算，作者自己换了轴向时，按实际位移翻转该轴。

| 编码 | 级别 | 判定 |
| --- | --- | --- |
| RJD5001 | error | 处理器、函数或按钮抛出异常（常见为读取值为 none 的实体引用）。位置经 source map 指回 `.rj` 行列；开局初始实例的 `on start` 出错也能定位 |
| RJD5002 | error | 全局状态、实体位置/旋转/缩放/朝向或属性出现 NaN / Infinity |
| RJD5003 | warning | 不操作时 1 秒内就结束；只有一个 `when` 会产生该结局时指向它 |
| RJD5004 | warning | 有可比较的对局，且所有输入策略的每一帧都与不操作时相同。已有开局即结束或运行出错时不报 |
| RJD5005 | warning | 存活实体比开局多出 500 个以上；该局结束，不再开新局 |
| RJD5006 | warning | 可操控的 3D 实体跌过引擎的 −80 米清理线，或实体超出开局布局在某轴上向两端各扩展 `max(1000 米, 10 × 该轴跨度)` 的范围。后者供开放世界和传送玩法人工判断 |
| RJD5007 | warning | 所有种子的 seek 对局均曾推进，随后一直到本局结束预算，连续至少 5 秒有输入而状态和实体保持静止 |
| RJD5008 | error | 从调用 `end()` 起，到同帧其余处理完成，或随后 1 秒继续输入时，数值状态发生变化。后续帧与浏览器共用推进逻辑 |
| RJD5009 | error | 在同一种子、内部实体编号和输入条件下执行真实重开，时间、阶段、全局状态或实体与第 0 帧不同。在仍进行的对局中也抽查会调用 `restart()` 的游戏按钮 |

报告在 `strategies` 中列出每个策略的局数、胜负、未结束、出错和最快胜利时间，在 `states` 中记录数值状态的范围。每局从加载游戏时设置种子，因此使用 `rand()` 的状态初值也可复现。需要批量回放时可指定 `--runs 200 --seconds 3 --budget-ms 120000`，每个种子各跑三种策略。用尽时间时，`truncated` 为 `true`，已跑帧数随机器负载而变。RJD5004、5007 只在完成输入对照后报告。没有胜局只计入统计，具体路线和设备输入由浏览器验收。

开局或玩法推进中出现可定位的 RJD5001 时，首次异常会尝试生成 `reproduction`。缩减先成组移除活动输入帧，再从剩余帧中逐项尝试删除移动、点按、指针坐标或按键等字段。两步共用 48 次重放和 1.5 秒的上限，保留原帧时序。每次删减都要重现同一异常类型、消息和源码位置。报告包含种子、故障帧、原输入帧数和最多 32 帧的复现输入。`engine_run` 在 `details.reproduction` 返回路线，`play_game` 会把路线附在预检失败信息中。

`node dsl/dist/rjc.mjs bots <工程目录> --replay <报告.json>` 可读取 CLI 报告、`engine_run` 回执或单独的路线 JSON。重放抛出运行期异常时返回退出码 1，并用当前版本的 source map 定位。修复后可用同一路线回归。

2026-11-20 离线回放中，机器人在 6 份通过独立浏览器验收的成品上均找到胜局。按版本核对的 7 次历史试玩失败均未触发运行期错误，实验开关继续默认关闭。样本、失败原因与复现命令见[无头试玩回放记录](evidence/dsl-headless-bots-20261120.md)。

## RJ-Env v1

DSL 的 Web 生成物在 `window.__ruojingReady` 后提供 `window.__rj`。`version` 为 `1`。

| 调用 | 行为 |
| --- | --- |
| `reset(seed = 1)` | 用 uint32 种子重新求出状态初值和开场实体，进入手动步进，返回开场观察。 |
| `step(input = {}, dt = 1/60)` | 用指定输入推进一帧并返回观察。`dt` 单位为秒，可用 `move`、`pointer`、`down`、`press`、`tap` 和 `click` 注入逻辑输入。 |
| `observe()` | 读取 `time`、`phase`、`result`、`states`、`entities`、`players`、`score` 和 `events`。`players` 存放根据 DSL 输入处理推断的玩家实体 ID。 |
| `resume()` | 恢复浏览器时钟和设备输入。 |

`events` 包含最近一帧的模拟时间戳。`state.changed` 带状态名及前后数值，可按工程约定从奖励状态的增加或生命状态的减少读取事件。`player.died` 记录玩家实体被移除，`game.ended` 记录 `win` 或 `lose`。用 `rjc bots ... --strategy seek --reward-state score` 可取得选定策略的逐局首奖、首次死亡和结算时间。体验曲线按时间点统计累计比例，种子数包括时限内未结算的局。

## 生成代码阅读与原生扩展

四个目标均按事件命名处理器，例如 `Player_OnUpdate`、`Player_OnCollide_Coin`、`Player_OnInput_jump`；重复的同类事件追加 `_2`、`_3`，新增其他事件不会导致原有处理器整体改名。实体属性初始化函数使用 `Player_InitProperties`。名称会转成合法标识符并避开冲突，原始中文名可从来源注释与数据表中查看。

UE 的 `RjGame.cpp` 保存玩法函数、按钮回调和胜负条件，`RjGameData.cpp` 保存场景数据与注册，`RjGameLogic.h` 提供共同声明。玩法仍使用 `RJValue`、属性表和运算助手来维持跨引擎语义。

**在 UE 里调速度：** 编译并打开导出的工程，在「编辑 → 项目设置 → 游戏 → RuoJing Gameplay」修改 `Player.speed`，再开始试玩，无需改 C++。在蓝图中添加 `Get Class Defaults`，选择 `RuoJing Gameplay`（`RjGameplaySettings`），从 `Player.speed` 引脚读同一个默认值。无需在关卡里放置额外的 Actor。

- 仅实体或预制体的 `int`（安全整数）、`float`、`bool`、`string`、`vec2` 和 `vec3` 字面量初值生成设置；向量使用 DSL 坐标与单位。没有可调参数的工程不生成此设置页。
- 每个新实例（包括动态生成、子实体、重开）按原声明顺序取初值。例如 `prop stride: float = speed * 2` 不另设开关，始终按该实例的初始速度计算；之后 DSL 修改实例属性不会改动项目默认值。蓝图引脚不是某个场上实例的实时属性。
- `RjGameplaySettings.h` 随 DSL 重新生成。UE 保存的覆盖值在 `Config/DefaultGame.ini`，重新导出会保留；删除对应覆盖项并重新打开工程即可回到 DSL 默认。若维护的是旧导出工程，且自己的 `Build.cs` 缺少依赖，可将 `DeveloperSettings` 加到 `PublicDependencyModuleNames`，或重新导出到新目录。

每个导出工程自带 `README.md`，ZIP 也包含它，说明入口文件、来源注释、原生扩展和独立接手方式。原始 DSL 源文件保留在若境工程根目录。交付给还要用 DSL 开发的人时，在项目页点「下载工程」，把原始源码包与目标引擎 ZIP 一起提供。

[原生扩展示例](../dsl/examples/native-extension/README.md) 包含同一份 `main.rj` 与四个平台的 `reportScore` 实现。它演示“修改原始扩展 → 再编译 → 导出副本更新”，并验证原始扩展和新增手写文件保留、导出副本手改仍触发 RJD4002。复制整个导出工程后也可在目标引擎中独立维护，但引擎侧修改不会反向同步到 DSL。

类型检查、105 项编译器测试、真实 Godot 轨迹与两份 UE 5.8 构建结果见[生成代码可读性验收记录](evidence/dsl-readable-20261117.md)。玩法参数覆盖和实际蓝图调用见 [UE 玩法参数验收](evidence/dsl-ue-gameplay-settings-20261118.md)。

## Godot 导出与跨引擎一致性

`engine_export(target="godot")`（创作页导出目标选“Godot 4 工程”）把同一份源码编译到 `export/godot/`：

| 文件 | 内容 |
|---|---|
| `scripts/main.gd` | 本游戏的数据表，以及由处理器、函数、UI 绑定、胜负条件编译成的 GDScript 方法 |
| `scripts/rj.gd` | 标准库支持源码：输入、AABB 物理、实体生命周期、UI、相机、音频、轨迹协议 |
| `scenes/main.tscn` | 只挂主脚本的入口场景，场景内容由代码搭建 |
| `project.godot` | 种子文件：只在不存在时写入，之后归 Godot 编辑器管理，不计入生成物偏离检测 |

整个导出不调用模型。为了让两个引擎算出同样的逻辑状态，Godot 一侧没有使用引擎自带的物理和 `Vector3`（32 位浮点），而是把 Web 支持库的步进顺序和 AABB 碰撞逐函数移植过去，数值全部是 64 位浮点。因此手感与 Web 相同，也因此不具备 Godot 原生物理的特性。

导出后的验证取决于本机环境，结果写在 `details.verification`，界面按原样显示：

| 值 | 含义 |
|---|---|
| `trace_matched` | Godot 导入、无头运行无报错，且逻辑轨迹与 Web 一致 |
| `runtime_observed` | 工程含 `extern fn` 或查询 `modelPlaying`：只确认导入和运行无报错，没有比对轨迹 |
| `generated_unverified` | 未找到 Godot 4：只生成和打包，没有运行 |

轨迹不一致返回 `DSL_TRACE_MISMATCH` 并指出第一处差异（帧号、字段、两边的值），不打包；这表示编译器后端有差异，不是源码错误。

**轨迹协议。** 两个后端的支持库都实现同一个入口（Web 为 `window.__ruojingTrace(script)`，Godot 为 `-- --rj-trace=脚本 --rj-out=输出`）：重开一局，固定 60 Hz 步长，按脚本注入逻辑输入（摇杆向量、按下/按住的输入名、点按、重开），随机数切到固定种子的 mulberry32，每帧记录时间、阶段、结算、全部 state，以及每个存活实体的编号、类型、位置、旋转、朝向、着地和属性。默认脚本 500 帧，覆盖四个方向、斜向、跳跃、动作、点按和一次重开。Web 一侧在 Node 里执行生成的 `src/main.js`，页面与 three.js 用空壳替身；`rjc compare` 要求结构、字符串、布尔完全相同，数值相对差不超过 1e-9（两个引擎的 `sin`/`atan2`/`exp` 末位舍入可能不同）。

比对的是逻辑，不包括画面、音频、真实键盘与触屏事件、帧率波动。含 `extern fn` 的工程不比对：手写的原生实现不在保证范围内，也不在 Node 里执行。`modelPlaying` 读取模型实际加载和播放状态，不能用 Node 的 three.js 替身复现；包含该查询的工程也只做真实导入和运行检查，不把未比对记为一致。

移植时用真实 Godot 对照发现并修掉了 Web 运行库的几处问题，旧编译器（第 0 阶段冻结版）可复现：后面的 `state` 初值引用前面的 `state` 会在页面加载时报错；`on collide(o: entity)` 从不触发；`gravity false` 不生效；`!=` / `==` 比较两个实体总是判为相等；UI 文本里的 `{v.x}` 取不到向量分量；改过分量的向量 state 重开后不复位；3D 的 `plane` 网格被渲染成竖直的墙。这些都有回归用例。

## Cocos / UE 导出与第 4 阶段验收

同一份源码可以通过 `engine_export(target="cocos")` 或 `engine_export(target="unreal")` 导出，无需模型改写游戏。Cocos 产物包含 `assets/scripts/` 下的 TypeScript 支持库、游戏处理器、入口场景与确定性的 `.meta`；UE 产物包含 `.uproject`、UBT 构建文件、`Source/` 下的 C++ 逻辑与数据、GameMode 和运行库，场景由代码搭建。

作者统一把资源放在源码工程的 `assets/`。导出到 Cocos 时复制为 `assets/resources/`，导出到 UE 时复制为 `Content/Imported/`，保留子目录和文件字节；ZIP 包含资源与工程说明，不带引擎缓存。有 UE 时导出会执行随包脚本，把引用的资源导入成引擎资产；无 UE 时保留资产清单和脚本供稍后导入。`native/cocos/*.ts` 与 `native/unreal/*.cpp` 提供各目标的 `extern fn` 实现；缺少实现时报 RJD4001。

| `details.verification` | Cocos / UE 导出含义 |
|---|---|
| `build_passed` | 本机 Creator 的 web-desktop 构建通过，或 UE Development Editor C++ 编译通过 |
| `generated_unverified` | 未检测到对应引擎，只生成和打包；界面显示“已生成，未验证” |

构建失败返回 `DSL_COCOS_BUILD_FAILED` / `DSL_UE_BUILD_FAILED`，不产出新的交付包。Cocos 网页构建需生成 `index.html`。设置可以留空自动探测：Creator 优先使用明确指定的编辑器，Dashboard 路径仅用于寻找实际的 `CocosCreator.exe`，不会启动 Dashboard 来构建。UE 支持 `UnrealEditor-Cmd.exe`、其 `Win64` 目录或引擎根目录；Windows 也探测固定盘上的 `UE/UE_5*` 和 `UE/UE5*/UE_5*` 布局。探测不写回设置。

复跑第 4 阶段时，先构建 DSL 编译器，再在仓库根目录指定新的输出目录。需要覆盖探测时可分别加 `--cocos-path <CocosCreator.exe>` 和 `--unreal-path <UnrealEditor-Cmd.exe>`：

```powershell
npm --prefix dsl run build
.venv/Scripts/python.exe -X utf8 -B core/scripts/verify_dsl_stage4.py --output .validation/s4-recheck
```

脚本通过产品导出接口构建 2D、3D 样例，检查 ZIP 的资源字节、README 和缓存排除规则，并调用两个运行验收脚本。汇总在输出目录的 `report.json`。仅检查无编辑器时的导出行为，用 `--without-editors` 代替两个编辑器参数；报告标记 `source_only`，不会启动引擎或浏览器。

对于自己的工程，构建等级不等于运行验收，可单独执行以下脚本：

```powershell
# 先通过导出接口生成并构建工程，或使用 rjc build 配合引擎 CLI 构建
node core/scripts/verify_dsl_cocos.mjs --project 游戏源码目录 --build 游戏源码目录/export/cocos/build/web-desktop --out .validation/cocos-runtime
.venv/Scripts/python.exe -B core/scripts/verify_dsl_unreal.py --project 游戏源码目录/export/unreal --editor UE安装目录/Engine/Binaries/Win64/UnrealEditor-Cmd.exe --out .validation/ue-runtime
```

Cocos 脚本用真实构建产物在无头 Edge 中运行，并与 Web 的同一输入脚本逐帧比较。UE 脚本重新编译并用 NullRHI 启动游戏，要求初始化、步进和正常退出的日志标记，检查运行时断言及错误；UE 返回码为零但日志出现 ensure 也会失败。UE 这一步不验证画面或跨引擎轨迹。

本机已用 Cocos Creator 3.8.8 与 UE 5.8.4 验收 2D、3D 场景，详见[首轮记录](evidence/dsl-stage4-20261117.md)及[空设置复验与 DreamShader 验收](evidence/dsl-stage4-20261118.md)。Cocos 的 3D sprite、UE 的 torus / sprite 报 RJD4003；UE 的不等径圆柱仍有 RJD4004 等径近似提示，模型资源加载也用该码提示导入要求。UE 基本体材质支持贴图乘颜色、金属度、粗糙度、自发光和透明度；默认使用原生材质，也可从同一份 IR 输出 DreamShader `.dss`。启用方式与回退规则见[交付说明](dsl-delivery.md#可选-dreamshader)，原生材质实测见[材质验收记录](evidence/dsl-unreal-materials-20261117.md)。字体和引擎原生物理的差异不在上述构建保证内。

## 第 0 阶段：真实模型三组对照

固定题目：基础三金币、不同分值、危险物、倒计时、反向路线。A 组使用生产 web_engineer 写原生 JS；B 组使用 dsl_engineer 写 .rj；C 组使用相同角色及 TS 参考写 .rj.ts。每题轮换执行顺序，每次使用独立 Services 目录、相同模型、预算与功能要求。需求明确页面就绪即开局，避免开始菜单与固定输入流程不匹配。

默认 `--suite pilot` 保留原来的五道题。`--suite holdout` 使用另五个未参与本轮语言规则制定的收集游戏需求，包括首枚多分、提前达到目标和反向危险路线。两套题独立选题、独立报告，不合并为一次对照。`self-check` 只验证参考游戏和浏览器断言，不能衡量模型的首检通过率、修复轮数或费用。

```powershell
# 在 core/ 下运行；需要本机 Edge / Chrome
python -B scripts/benchmark_dsl.py --mode self-check --output ../.validation/dsl-control
python -B scripts/benchmark_dsl.py --mode self-check --suite holdout --output ../.validation/dsl-holdout-control
python -B scripts/benchmark_dsl.py --mode live --suite holdout --arms web dsl --output ../.validation/dsl-holdout-live
python -B scripts/benchmark_dsl.py --mode live --output ../.validation/dsl-live --url https://api.deepseek.com --model deepseek-flash --input-price 0.15 --cached-input-price 0.003 --output-price 0.6 --price-source https://api-docs.deepseek.com/quick_start/pricing/
```

密钥从 RJ_TEST_KEY 或隐藏输入读取，不写入输出。独立实验直连指定地址（trust_env=False），不改变产品的代理设置。默认最多 32 Agent 步、48 模型请求、120 万累计 token、8000 单次输出 token、600 秒；使用 high 档位的步数容量和 prototype 范围。较低质量档位仍可能把实际步数压到 12/20，实际 production 配置记录在结果中。view_image / review_playtest 在三个冻结角色配置中统一移除，此次只评估功能。

独立浏览器 oracle 验证桌面与手机的真实初始状态、输入拾取首枚金币、自然胜负、一次性计分、结算后冻结、点击重开及金币恢复。倒计时题另外验证不操作时失败。先运行禁用移动的负例，确认断言能失败。浏览器脚本和可运行的参考解保存在评测端。

报告 v3 从第一次完成的 `dsl_check`、`engine_validate` 或 `engine_run` 读取 `ok`，不搜索日志；有 warning 仍可通过。DSL 工具给出 `outcome`、`next` 和原始诊断；运行事件另存不受摘要截断影响的错误码和警告码。JSON 和 Markdown 按组汇总首检失败原因，同一题同一次首检的同一错误码只计一次，不把警告当错误；旧事件没有回执时保留通过/失败，不能从截断的文字补猜码。修复轮数从首检失败起算：有工程文件变更且再次检查才算一轮，多次写入只算一轮，原样重试不计，首次成功后停止；一直未通过与从未检查分开标注。最终交付继续以独立试玩为准。上述留出题 `live` 示例需要 `RJ_TEST_URL`、`RJ_TEST_MODEL` 和 `RJ_TEST_KEY`；没有明确单价时不判断费用门槛。

**运行开关对照。** `--arms` 选择 `dsl` 或 `ts`，`--baseline-agent-setting KEY=VALUE` 设置两组共有的值，`--compare-agent-setting KEY=VALUE` 设置候选组的差异。可选 `dsl_check_source_context`、`dsl_check_full_source`、`dsl_deduplicate_source` 和 `dsl_headless_bots`。基线使用默认值及显式指定的共有设置。候选组记为 `<写法>-candidate`。两组按题目轮换先后顺序，共用冻结的编译器、Harness、模型和预算。开关对照的 `gate` 记为 `not-applicable`，采用条件由实验事先确定。报告另列首检失败到首次通过之间，每次检查失败后、下一次改动前的 `read_file` 次数。

基准默认遇到模型请求故障即返回。指定 `--retry-transient` 时，临时 HTTP 状态或响应输出前的临时传输故障最多重试一次。基准遵守服务端要求的等待时间，超过 60 秒就结束本次调用。每次尝试计入 `--max-requests`，`model_calls` 逐项记录请求编号、错误码、可用的 HTTP 状态或传输异常类，重试的 `retry_of` 指向第一次失败。已开始输出后发生中断会单独记录。用量缺失的请求使整次用量和费用保留为未知，报告另列已报告的部分。

```powershell
python -B scripts/benchmark_dsl.py --mode live --suite holdout --arms dsl --compare-agent-setting dsl_check_source_context=true --repeat 3 --output ../.validation/dsl-source-context-ab --input-price 0.15 --cached-input-price 0.003 --output-price 0.6 --price-source https://api-docs.deepseek.com/quick_start/pricing/
```

**编译错误修复题。** `--suite repair` 在五个已有收集游戏的 `main.rj` 中各放入一处缺陷，覆盖实体名拼写、移动参数、分数初值类型、网格类型和重复声明。每次运行先用冻结的编译器核对错误码、源文件和行号，并在报告的 `seed_check` 中记录初始源码 SHA-256。这个预检独立于 Agent 会话。两组拿到相同的带错文件，题面都要求先用 `dsl_check` 复现，再修复并试玩。这个套件测量已经遇到编译错误时的修复成本。

已有工程还可用 `--compare-repair-tools` 单独对照常规工具和运行级 `dsl_repair` 工具集。报告记录首轮工具数量、工具定义及系统提示的估算 Token，以及实际模型调用和 HTTP 尝试。该参数只适用于修复套件。对照源码去重时，两组均开启诊断源码并使用常规工具。对照工具集时，两组均使用默认诊断设置。

```powershell
python -B scripts/benchmark_dsl.py --mode self-check --suite repair --output ../.validation/dsl-repair-control
python -B scripts/benchmark_dsl.py --mode live --suite repair --arms dsl --compare-agent-setting dsl_check_source_context=true --max-run-tokens 600000 --output ../.validation/dsl-repair-live
python -B scripts/benchmark_dsl.py --mode live --suite repair --case repair-bronze-bonus --case repair-west-express --baseline-agent-setting dsl_check_source_context=true --compare-agent-setting dsl_check_full_source=true --retry-transient --max-run-tokens 600000 --output ../.validation/dsl-repair-full-source
python -B scripts/benchmark_dsl.py --mode live --suite repair --case repair-bronze-bonus --case repair-west-express --baseline-agent-setting dsl_check_full_source=true --compare-agent-setting dsl_deduplicate_source=true --retry-transient --max-run-tokens 600000 --output ../.validation/dsl-repair-dedup
python -B scripts/benchmark_dsl.py --mode live --suite repair --case repair-bronze-bonus --case repair-west-express --compare-repair-tools --retry-transient --max-run-tokens 600000 --output ../.validation/dsl-repair-tools
```

费用按服务返回的输入、缓存输入、输出用量和显式单价估算，不等于实际账单。所有调用（包括摘要）计入；功能成功由独立 oracle 决定，Agent 完成状态另列，达到固定预算的尝试计为已测量。缺失用量、缺失价格、配对未完成或少于五题时不批准后续阶段。门槛为候选总费用降低至少 30%，且独立试玩成功数不低于 Web，成功数须大于零。通过者中选择费用最低的语法。

输出保留 report.json / report.md、每次调用用量、原始运行、独立断言和截图、编译器副本、角色参考快照、评测源码副本及 SHA。正式结果已记入 docs/evidence/dsl-stage0-20261116.md 及同名 JSON；预跑和中止轮次保留在 .validation，不并入正式结论。五题的一轮小样本只覆盖收集类游戏，不证明趣味性、复杂游戏、跨引擎一致性或统计显著性。

## 打包与验证

`desktop/scripts/stage-core.mjs` 构建并暂存 dsl/dist/rjc.mjs，与 core/、node/ 同级；内置 Node 直接运行。`third-party-notices.mjs` 另外收集实际打进编译器的 TypeScript LICENSE.txt 和 ThirdPartyNoticeText.txt，即使 npm 把它标为 devDependency。

编译器测试覆盖语法、类型、确定性 scatter、两语法等价输出、拒绝未支持 TS、输入与碰撞运行语义、外部函数、生成物改动检测、过期文件清理、参考示例可编译性，枚举、repeat、层级、动画与 attach/detach 的语义和诊断（`tests/v1.test.ts`），以及 Godot 代码生成、种子文件、轨迹重放与比对。设置环境变量 `GODOT` 指向 Godot 4 可执行文件时，另外用真实引擎重放五个用例（trace-2d/3d/edge/anim/tree）并与 Web 轨迹比对；未设置时这五项跳过。后端专项覆盖项目写保护、导出、角色提示、源码读写和修订语义。浏览器 oracle 属于真实游戏行为验证，不代替视觉或人工体验评审。
