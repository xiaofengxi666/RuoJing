# 单智能体自主规划设计（第一版）

让模型在用户给定的目标、范围和验收标准内决定实施顺序。遇到跨模块需求，若境原生单智能体先读工程，在同一会话中列出少量可验证的步骤，再根据代码、工具和试玩结果调整后续工作。改文案或单个数值这类局部需求直接执行。第一版可在「设置 → Agent 运行 → 高级设置 · 对照实验 → 单智能体自主规划」开启 `agent.execution_plan`，默认为关闭，新运行启动时读取设置。

## 现有规划与恢复

专家团由制作人调用 `submit_plan` 提交任务依赖图，可选计划确认，调度器按依赖执行。失败后的重新规划受 `agent.max_replans` 限制。单智能体启动时用整段需求创建一项任务，摘要固定为「单智能体独立制作与自测」。自定义流程会把用户勾选的固定步骤附到任务指令中，作为本次制作范围。完整 Web 游戏交付时，运行时核对最终工程版本的引擎校验、运行和桌面键鼠、手机触控试玩证据。[专家团规划](expert-runtime.md#使用-codex-或-claude-code-运行专家团) · [失败后重新规划](expert-runtime.md#失败后重新规划) · [单智能体入口](../core/ruojing/runtime/team.py#L1198) · [Web 交付判定](../core/ruojing/runtime/agent_delivery.py#L96)

- 服务重启后，符合现有恢复条件的运行从执行日志和检查点接续。[会话持久化与重启恢复](expert-runtime.md#会话持久化与重启恢复)
- 任务已以 `incomplete/max_steps` 结束且有新进展时，协调器 `_resume_sessions` 可在原会话追加步数。常规续步次数由 `max_session_resumes` 控制，默认 `0`。原生 Agent 在任务运行中也可因近期有效产出延长步数，由 `max_continuations` 控制，默认 `1`，并受剩余预算和进展条件约束。[协调器续步](../core/ruojing/runtime/team.py#L1768) · [Agent 循环内延长](../core/ruojing/runtime/agent.py#L1075) · [默认配置](../core/ruojing/agent_features.py)

## 步骤清单与任务卡

1. 在原制作任务上增加可选的执行计划字段。计划记录版本号和有序步骤，每步有稳定 ID、简短目标、状态和可选证据引用。状态为待办、进行中、已完成或阻塞。调度、产出检查、续步和 `_delivery_state` 读取 `tasks[]` 中的制作任务及其实际工具结果。[交付判定](../core/ruojing/runtime/team.py#L1308)
2. 创作会话用 `update_execution_plan` 提交和更新计划，共用原任务的权限与预算。模型在发现新依赖、验证失败或收到用户补充时，可以调整剩余步骤并记录简短原因。计划改动沿用同一工作项的 ID。会话整理历史后，模型可省略 `steps` 回读当前清单。
3. 计划版本和快照随工具回执写入执行日志，后续检查点保存该版本。回执落盘后发布带任务 ID 的更新事件。任务卡先读取运行快照，再按计划版本接收更新。重启时用检查点和其后的已确认回执恢复清单，补发尚未发布的更新。任务卡和运行回放按计划版本去重，回放显示当时保存的步骤。[会话状态持久化](../core/ruojing/runtime/rollout.py#L76) · [运行回放](run-replay.md)
4. 验证步骤可以引用已有引擎工具回执或试玩报告。服务端按本次运行中的实际结果核对引用、通过状态和工程修订号。旧修订的报告仍可查阅，对应的验证步骤显示「待复验」。最终交付由现有验证规则使用当前版本的证据判定。[试玩证据](../core/ruojing/tools/playtest.py#L70)

## 第一版验收

- 跨模块需求在同一制作任务中给出多个步骤。让手机试玩出现一次可诊断的失败，模型更新剩余步骤的顺序并说明原因，修复后关联新版本的试玩回执。简单改动直接进入制作，任务卡按原有进度展示。
- 在计划更新的工具回执已落盘、下一次检查点尚未写入时重启 Core。任务卡恢复最后一次确认的步骤状态，刷新和重新连接后仍能看到同一版本。回放可看到重启前保存的更新，已确认的工程操作只执行一次。
- 引擎或试玩证据对应的工程发生变更后，任务卡提示复验。即使步骤已勾完，完整 Web 游戏只有获得最终修订的必需证据才通过交付。在默认 `max_session_resumes=0` 的条件下也要覆盖检查点恢复。

## Web 对照评测

`execution_plan` 已登记到正式 Agent 设置及 `--compare-agent-setting`。基线取默认值，候选开启计划。固定模型、Harness、起始工程、制作方式、知识设置、预算、请求上限及浏览器条件。每组使用隔离工程，跨轮交替执行顺序。从 `core/` 执行，真实模型凭据由环境中的 `RJ_TEST_URL`、`RJ_TEST_MODEL` 和 `RJ_TEST_KEY` 提供，输出目录须为新目录。[开关登记](../core/ruojing/agent_features.py) · [对照选项](web-benchmark.md#运行开关配对对照)

主样题 `portrait-tower-save` 要求把现有塔防改为竖屏并保留旧存档。两组从同一份工程和旧档夹具开始。独立浏览器检查 390×844 下触控建造和升级、旧档的塔位置与等级以及金币和波次、打完一波后自动保存、刷新读回新进度，并检查桌面键鼠操作与手动保存反馈。小题 `fix-restart` 用于观察直接执行的开销，结果按题汇报。[题目定义](../core/benchmarks/web-v1.json)

```powershell
$benchmarkArgs = @(
    '--mode', 'live', '--execution-mode', 'agent', '--production-route', 'engine',
    '--quality', 'high', '--knowledge', 'off', '--no-ai-image', '--no-ai-3d',
    '--case', 'portrait-tower-save', '--case', 'fix-restart',
    '--repeat', '3', '--max-requests', '60', '--max-run-tokens', '600000', '--timeout', '900'
)
..\.venv\Scripts\python.exe -B scripts/benchmark_web.py @benchmarkArgs --aa --output ../.validation/execution-plan-aa
..\.venv\Scripts\python.exe -B scripts/benchmark_web.py @benchmarkArgs --compare-agent-setting execution_plan=true --aa-report ../.validation/execution-plan-aa/report.json --output ../.validation/execution-plan-ab
```

先用 `--aa` 测出 `assertion_effect.pair_spread`，再用同一版本的评测代码运行开关 A/B。`--aa-report` 核对两次的基线条件和运行指纹，A/B 报告用 AA 阈值判定独立浏览器断言通过率的变化，并记录候选丢失的基线通过断言。结合预算内交付率、耗时、重复工具失败、实际模型请求数和 Token 用量判断是否值得转为稳定开关。小样本或缺少有效 AA 阈值时，按初步观察报告。[AA 判定口径](web-benchmark.md#harness-配置对照)

某项试玩断言失败后，工程修订发生变化，并在同一设备和场景重跑该断言，计为一次返工。每个设备、场景、断言与失败修订的组合最多计一次，缺少匹配复验的失败记为待复验。报告记录 `playtest_rework` 和 `playtest_pending_retests`，开启组还用 `execution_plan_adjustments` 记录初版计划后的步骤增删和重排次数。
