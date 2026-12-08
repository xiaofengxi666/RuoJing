# 能力状态、工具结果与交付

若境继续使用同一 FastAPI 后端。创作入口、专家编排、素材服务和 LLM 服务是逻辑模块；专家通过现有工具注册表调用能力，调度器按任务依赖推进。Web 快速直出与专家团队共用工程保护、故障恢复和验收约定。

```mermaid
flowchart TD
    A[创作入口与需求确认] --> B[任务路由与专家编排]
    B <--> C[LLM 服务]
    B --> D[统一工具注册表]
    D --> E[素材服务与 Blender]
    D --> F[工程与引擎适配]
    F --> G[AOT：共享 Rust 核心]
    F --> P[本机平台工具链：微信 / Android]
    P --> J
    G --> H[WebAssembly 与 Windows 原生宿主]
    E --> I[游戏工程与资产]
    F --> I
    H --> J[实际运行与验收]
    I --> J
    J -->|问题与回归| B
    J -->|验收通过| K[导出交付]
```

## 四种状态分开呈现

微信与 Android 的接口、配置与验证范围见 [本机工具链](local-toolchains.md)。平台适配器复用现有工具注册表，不要求普通应用经过 AOT。

「设置 → 设置总览 → 能力与执行状态」及 `GET /api/capabilities/status` 提供相同的只读视图。

| 字段 | 证明什么 | 不证明什么 |
| --- | --- | --- |
| `configured` | 必要配置或本机先决条件已找到 | 网络可用、账号有额度、项目能编译 |
| `connection` | 最近实际调用观察到的连接状态 | 某个生成操作成功或服务永久健康 |
| `operations` | 适配器实现或用户声明的操作支持；`null` 表示未知 | 所有模型、服务版本都支持该操作 |
| `last_execution` / `executions` | 对应配置、操作、目标最近一次调用的结果 | 当前项目或新任务已通过 QA |

连接状态为 `unknown / reachable / unreachable / not_required`。本机工具无需远端连接；远端连接观察有效期为 300 秒，过期显示未知，执行记录仍保留。HTTP 鉴权失败也可能表示服务器可达，此时执行结果仍为失败。未发出请求的配置错误不产生连接检查时间。

读取状态不会请求模型、生成素材或自动付费。模型连接测试沿用现有按钮，会发送短请求；未保存表单的测试不认证当前已保存配置。服务配置指纹改变后，旧结果不用于新配置；并发的旧配置请求晚返回也不会覆盖新配置结果。

状态概览最多保留 256 个「能力 / 操作 / 目标 / 配置」记录，后台重启后清空，不向浏览器返回配置指纹、密钥、提示词或供应商原始响应。持久化的任务执行记录仍保存在原有 JSONL 日志；概览不参与 QA 判定。

LLM 的工具调用和视觉支持仅采用用户的能力声明，未知显示「未声明」。混元本地文生 3D 依赖服务启动参数，不能仅凭 URL 判断支持。Unity、Unreal、Cocos 尚未实现的自动运行明确显示「不支持」。AOT 的目标先决条件另外区分 `validate / run / export`。

## 任务环境检查

项目页的「工作空间 → 任务环境检查」按当前制作路线检查默认模型和所需本机工具。可切换浏览器试玩、Blender 建模或项目引擎，结果提供对应设置入口。检查读取已保存的能力声明和最近连接观察，实时建模通道开启时会查询本机 Blender 连接。CLI 与桌面使用同一接口。

```powershell
ruojing doctor --project prj_xxx --task playtest --json
```

`GET /api/projects/{pid}/doctor?task=auto` 返回每项的状态、说明和设置入口。必需条件缺失时 CLI 返回 1，仅有待核对项时返回 0。运行 CLI 前请按工作空间 CLI 的方式连接并认证已启动的 Core。

## 工具结果约定

现有 `ToolOutput` 和工具完成事件保留 `artifacts / usage / error_code / uncertain / timed_out`，新增 `error_category / elapsed_ms`。失败仍保留已交付的产物和已知用量，回放读取同一份结果，不重复执行工具或重复计费。

| 类别 | 典型错误码 |
| --- | --- |
| 配置缺失 | `NOT_CONFIGURED`、`AOT_TOOLCHAIN_UNAVAILABLE` |
| 操作不支持 | `UNSUPPORTED_OPERATION`、`AOT_UNSUPPORTED_TARGET` |
| 输入错误 | `INVALID_ARGUMENTS`、`AOT_INVALID_PROJECT` |
| 权限或鉴权 | `PERMISSION_DENIED`、`AUTHENTICATION_FAILED` |
| 网络或容量 | `CONNECTION_FAILED`、`RATE_LIMITED` |
| 超时或取消 | `TIMEOUT`、`TOOL_TIMEOUT`、`TASK_TIME_BUDGET`、`CANCELLED` |
| 执行或产物失败 | `AOT_BUILD_FAILED`、`AOT_RUNTIME_MISMATCH`、`ARTIFACT_MISSING` 等 |

详细错误码继续保留模块语义，`error_category` 便于统一展示。模型 Token、图片/模型数量、服务商已返回的动画 credits、引擎耗时与进程数分别记录，不把缺失费用当作零，也不把图片数量换算成 Token。

取消继续抛出 `CancelledError`，本机子进程沿用进程树清理。云端生成开始后的取消或超时可能仍有远端作业在运行，标记 `uncertain`，不能声称服务商已取消或自动重做。排队期间尚未发出的请求可区分为 `dispatched=false`。待确认、预算暂停和恢复暂停不伪装成执行失败。

## 保持依赖与验收边界

制作人会看到已配置能力（7 类内置外部能力与已启用 MCP 服务）及近期调用摘要。Skill 和专家团可在 `capabilities` 中声明融合的抽象外部能力（内置能力 ID 或 `mcp:<服务ID>` / `mcp:<服务ID>/<工具名>`）与 `fallback` 降级方案，绝不绑定厂商密钥或私密地址。运行时按冻结的只读就绪状态自动指引工具调用或降级；声明 MCP 能力不会绕过项目工作空间的「共享 MCP」策略、工具路线限制（`html`/`blender` 路线禁用 MCP）或未信任服务审批。

正式创作和开发工坊试运行会在提交前检查所选 Skill 的必需能力。能力状态考虑配置、本次生成开关、制作路线和参与专家。选用 Skill 或专家团后，用户可以从创作栏手动开启相关生成能力。试运行项目默认独立，可在创建前为该项目开启共享 MCP。

可选资产步骤缺少服务或本次生成开关处于关闭状态时，可按明确的替代方案继续。已经提交的服务调用失败时，仍按工具错误处理。必需成果、工程实现和验收步骤须按计划完成。简单 Web 请求可快速直出，复杂任务按依赖分配给专家。[流程说明](direct-web-workflow.md) · [验收约定](expert-runtime.md)

AOT 提供 Web + Windows 的 2D 共享核心与交互宿主。Windows EXE 默认打开原生游戏窗口；自动运行另用检查模式验证两端状态、窗口绘制和输入后退出。工程页可选择 Web 或 Windows 导出，下载后的产物可独立试玩。共享逻辑使用 Rust，不提供任意 TypeScript 自动转原生或仓颉运行时；主观视觉与手感仍保留人工验收。[AOT 使用与验证](aot-bridge.md)

## 可重复验证

在 `core/` 目录执行 `python -m pytest -q tests/test_operation_status.py tests/test_aot_engine.py`。设置 `RUOJING_AOT_INTEGRATION=1` 后包含真实编译和浏览器检查。

完成前端构建后，在仓库根目录执行 `node core/scripts/verify_capabilities_ui.mjs`。脚本创建隔离数据目录，不读取用户凭据，验证真实双端运行、不支持目标失败、状态页桌面/手机布局及 WASM 方向键移动和计分。证据与示例工程保存在 `.validation/aot-capabilities-<timestamp>/`。
