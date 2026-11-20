# DSL 导出与资产交付验收 · 2026-11-17

本次完成共享构建能力、结构化诊断贯通和 UE 资产交付三项改进。
这是首轮历史记录；后续已补齐基本体贴图材质，并验证一个骨骼 glTF 样例的实际动作与 GPU 渲染，
见 [UE 材质与动画验证记录](dsl-unreal-materials-20261117.md)。下方保留首轮结果及当时的限制。
实现说明见 [DSL 导出、诊断与 UE 资产](../dsl-delivery.md)，能力表见
[构建能力参考](../build-capabilities.md)。[机器可读结果](dsl-delivery-20261117.json)记录实际验收状态。

## 验证结果

| 检查 | 结果 |
| --- | --- |
| DSL 回归 | 主体套件 103 项通过、5 项 Godot 实机用例跳过；新增能力契约用例 1 项通过 |
| 前端回归 | 273 项通过；调整后的能力契约用例另行通过 |
| 后端完整套件 | 初次运行 2281 项通过、6 项跳过、36 项失败；全部 36 项在宿主环境重跑通过 |
| 最终 DSL／引擎集成回归 | 135 项通过、1 项跳过、1 项 Godot 实机用例未选取 |
| 构建 | DSL 类型检查与单文件打包通过；前端类型检查与生产构建通过 |
| 文档一致性 | 能力参考生成器 `--check` 通过，已加入离线 CI |
| 无 UE 的交付 | 源码 ZIP、4 个原始文件、依赖清单、导入脚本齐全；3 项资产准确显示待导入 |
| UE5.8 实际交付 | `DeliveryEditor Win64 Development` 编译通过；静态模型、WAV、PNG 共 3 项导入与引用检查通过 |
| UE 重复导入 | 相同来源及依赖的 3 项资产均返回 `unchanged`；导出包包含实际 `.uasset` 与本次导入报告 |
| UE 启动 | NullRHI 启动、游戏逻辑 tick、正常退出均通过，未记录运行错误 |
| 真实 Edge | 四个目标、成功警告、源码位置打开文件、ZIP 下载、390px 显示、缺失资产失败共 6 项通过 |

完整套件初次失败涉及沙箱内真实浏览器的 CDP 连接中断和一个 stdio MCP 超时；相同测试在宿主环境
重跑全部通过。最终集成回归另行覆盖新增的依赖变化、资产保存失败、损坏／过期报告等情况。
本机沙箱账户随后出现进程启动错误，后续校验使用宿主执行。没有将这些环境错误计为产品修复。

## 资产与证据

真实样例是带外部二进制和 PNG 依赖的 glTF 三角模型、一个 WAV，以及显式声明的贴图。
导入器生成并验证的资源路径为：

- `/Game/Imported/hero_v2_de6121c6.hero_v2_de6121c6`
- `/Game/Imported/hit.hit`
- `/Game/Imported/checker.checker`

模型导入器实际生成的资源位于自己的子目录时，随包脚本保留它们，并创建与生成 C++ 引用一致的主资源。
重复导入同时比较模型、外部几何和贴图依赖的指纹；依赖变化会拒绝复用旧资源。文件篡改、缺失依赖、
无来源的已有目标、未产出资源、保存失败及错误报告均有失败回归覆盖。

本地完整日志、ZIP 与截图保存在仓库 `.validation/`：

- `dsl-delivery-p0-core.xml` 与 `dsl-delivery-p0-core-retry.xml`
- `dsl-delivery-p0-portable-current/report.json`
- `dsl-delivery-p0-native3/report.json` 与 `runtime/report.json`
- `dsl-delivery-p0-ui/report.json`、`desktop.png`、`mobile.png`

## 验证边界

Godot 实机用例因本机没有配置 Godot 而未执行。本次真实 UE 样例验证静态模型，未证明所有骨骼模型或
动作格式均能导入。命名动作缺失、歧义或骨架不匹配时，脚本会报错。

DSL 的 UE 基本体 `material.texture` 仍按纯色显示，结构化 RJD4004 会保留并展示。
NullRHI 验收证明启动与逻辑执行，不验证画面质量、玩法手感或跨引擎视觉一致性。
