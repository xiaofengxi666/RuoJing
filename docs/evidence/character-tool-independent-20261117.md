# 角色工具解耦第一阶段与 DSL 模型动作验收

2026-11-17，Windows / PowerShell。本次交付为[设计文档](../character-tool-independent-workflow.md)、第一阶段契约解耦，以及并行的 DSL 模型动作支持。快速路线按已确认的选择保留头、身分别生成；精修仍要求 `.blend`，快速和自由路线的来源工程可选。

## 已交付行为

- 创建版本时选择精修、快速或自由路线；阶段做法根据能力注册表显示执行方式及缺失配置。实际工具、来源工程及文件摘要进入确认记录和交付清单。
- 快速 / 自由路线可上传外部图片与 GLB，完成六阶段、实际检查、人工确认及 ZIP 交付。通用编辑副本支持同工具继续工程，切换工具时从冻结的 GLB 继续。
- 无 Blender 时，纯 Python 读取真实顶点、层级变换、静止蒙皮、贴图 / UV、权重及动作采样器。结构、测量、画面 / 人工、工具四层分别呈现。无法解码的压缩数据返回 unknown，不能通过；静止测量不代表动态外观通过。
- 本机 GLB / VRM 导入通过认证接口复制文件，单文件上限 200 MB；原 base64 上传仍为 20 MB。桌面原生选择器及桥接已实现。
- 可从当前版本动作阶段已确认的 GLB 直接检查并导出 VRM，仍要求真实人形映射、有效 blink / aa 及所需摆动链，不自动补造表情。
- DSL 提供 `playModel(entity, "idle", true, 1)`、`stopModel(entity)`、`modelPlaying(entity, "idle")`，支持具名子实体、循环、速度及重复请求不重置。与 `anim` 变换动画分开。

## 自动化结果

| 范围 | 结果 | 证据与说明 |
| --- | --- | --- |
| 角色后端专项 | 50 passed | routes / workflow / studio / improvements / avatar 五个测试文件 |
| 后端全量首次运行 | 2261 passed、36 failed、6 skipped | 失败为沙箱内浏览器 CDP 连接或 MCP 子进程超时；不能记作一次全绿运行 |
| 上述失败文件与 MCP 用例在沙箱外复验 | 89 passed、1 skipped | `.validation/character-phase1/backend-browser-tests.log`，覆盖首次失败用例 |
| Web 全量 | 272 passed | `.validation/character-phase1/web-tests.log` |
| DSL 全量 | 100 passed、5 skipped | `.validation/character-phase1/dsl-tests.log`；跳过的是可选 Godot 真机轨迹用例 |
| 模型动作最终专项 | DSL 5 passed，Web 3 passed | `dsl-model-animation.log`、`web-model-animation.log`；含 UE 布尔参数回归及真实 GLTFLoader / AnimationMixer 骨骼运动 |
| 构建与类型检查 | 通过 | Web 生产构建、DSL typecheck / build、桌面 `cargo check --offline --locked` |

后端专项在 `core/` 执行：

```powershell
..\.venv\Scripts\python.exe -m pytest tests\test_character_routes.py tests\test_character_workflow.py tests\test_character_studio.py tests\test_character_improvements.py tests\test_character_avatar.py --basetemp=E:\2\RuoJing-main\.ptr -p no:cacheprovider -q --tb=short
```

新增回归包括：无 Blender 的两条路线六阶段与 ZIP、100 倍尺度和错误上轴拒绝、缺 idle / walk、零权重、伪造 accessor 边界、压缩数据 unknown、损坏嵌套结构、负动作采样器索引、超过 20 MB 的本机导入、跨工具工程连续性及直接 GLB → VRM 的确认来源与摘要保护。

## 浏览器验收

真实 Edge 与生产 API 在隔离项目中执行；模型、图片、Agent 和 Blender 通道均为明确标记的合成夹具，没有付费调用。这些检查证明流程和数据契约，不证明角色生成质量。

| 路线 | 结果 | 本机证据目录 |
| --- | --- | --- |
| 快速 | 六阶段、头身分别选择、通用编辑回填、Python 检查、ZIP 与显式应用通过，Blender 调用 0 次 | `.validation/character-quick-1794917770869` |
| 自由 | 同上，Blender 调用 0 次 | `.validation/character-free-1794917166894` |
| 原精修 / Studio | 11 项检查通过，浏览器异常与 console error 均为空 | `.validation/character-workflow-1794918388702` |

快速 / 自由验收中的原生文件选择回调为模拟回调，之后实际调用本机路径导入接口、复制 GLB 并登记新尝试；没有人工点击真实操作系统文件对话框。桌面 Rust 构建检查通过不能替代这项人工验收。报告始终保留画面层为人工检查；自动测量通过后仍须勾选确认。

精修回归覆盖内联提问、局部参考图返工、候选人工选择、独立 Blender 编辑副本与 GLB 回填、原生动作授权、比例草稿撤销 / 重做、检查门槛、ZIP、停止与回退、刷新和窄屏。修正了验收夹具根据聊天历史猜测阶段的问题，改读真实流程阶段与当前尝试的目标槽位；浏览器在点击 Agent 编辑前等待能力加载完成。

复验命令：

```powershell
$env:RUOJING_PYTHON = 'E:\2\RuoJing-main\.venv\Scripts\python.exe'
node core/scripts/verify_character_routes.mjs
node core/scripts/verify_character_routes.mjs --free
node core/scripts/verify_character_workflow.mjs --studio
```

## 模型动作的引擎证据

| 后端 | 已验证 | 尚未验证 |
| --- | --- | --- |
| Web | 用真实 GLTFLoader 读取合成带蒙皮 GLB；骨骼随 AnimationMixer 改变，加载前请求、重复播放、停止、循环、速度、实例隔离和销毁均通过 | 生产角色美术及游戏手感 |
| Godot | 生成 AnimationPlayer 调用及实例动画库复制，编译器测试通过 | 本次未执行模型动画的真实引擎导入和播放 |
| Cocos | 生成 Animation / SkeletalAnimation 查找及播放逻辑，编译器测试通过 | 本次未执行模型动画的真实引擎导入和播放；其他 DSL 场景的[真机记录](dsl-stage4-20261117.md)不能代替这一项 |
| Unreal Engine | UE 5.8.4 原生 C++ 编译、glTF 实际骨骼及动画导入、游戏无头播放状态通过 | NullRHI 不提供画面证据，本次未测骨骼姿态数值、渲染与人工外观 |

UE 隔离项目位于 `.validation/cmu/ModelAnimation.uproject`。输入 `assets/hero.glb` 来自角色测量回归夹具，包含真实网格、蒙皮、idle / walk。实际导入得到一个 SkeletalMesh、Skeleton、PhysicsAsset 及两段 AnimSequence；测试脚本将资源整理成运行时约定：

```text
/Game/Imported/hero.hero
/Game/Imported/hero_idle.hero_idle
/Game/Imported/hero_walk.hero_walk
```

导入报告 `.validation/cmu/import-report.json` 为 `passed: true`。原生导入日志为 0 error、1 warning（合成三角网格未指定材质）。C++ 构建 `.validation/cmu/build-validation.log` 为 `Result: Succeeded`。这次实际编译还发现 `.rj` 的 true / false 被解析为标识符，需要在 C++ 生成器包装为 `RJBool`；已修正并加入回归断言。

UE 实际使用的命令（导入脚本与测试源码保存在隔离证据目录）：

```powershell
& 'E:\UE\UE5.8\UE_5.8\Engine\Binaries\Win64\UnrealEditor-Cmd.exe' 'E:\2\RuoJing-main\.validation\cmu\ModelAnimation.uproject' -run=pythonscript '-script=E:\2\RuoJing-main\.validation\cmu\import_model.py' -unattended -nullrhi -nosound -nosplash '-abslog=E:\2\RuoJing-main\.validation\cmu\import.log'

# 在 core/ 中运行；相同二进制已完成原生编译
..\.venv\Scripts\python.exe -B scripts/verify_dsl_unreal.py --project ..\.validation\cmu --out ..\.validation\cmu\smoke --editor 'E:\UE\UE5.8\UE_5.8\Engine\Binaries\Win64\UnrealEditor-Cmd.exe' --skip-build
```

`smoke/report.json` 为通过，退出码 0，启动、步进及正常退出标记齐全，错误列表为空。另逐项核对 `smoke/smoke.log` 的角色动作专用标记，避免仅凭通用启动成功判断动作可用：

```text
[rj] UE_MODEL_IDLE_OK
[rj] UE_MODEL_WALK_OK
[rj] UE_MODEL_STOP_OK
```

## 后续范围

网页拼装、未绑骨 GLB 比例写回、three.js 无头四视图 / 动作帧 / 精灵图、服务商多文件动作合并、自动修复、UE / Unity MCP、自由路线跳阶段，以及所有目标引擎的角色动画完整真机对照均未在本次实现。快速路线当前通过外部产物回填走完流程，不能将其描述为已能仅配 AI3D 自动完成头身拼装和交付。
