# 建模与游戏制作动作契约

若境在现有工具注册表中加入了可选的 `ActionSpec`，贯通 Blender 建模/导出、模型导入、引擎检查、Web 试玩与验收，并结合实时工具操作日志与 Blender GUI 事件记录场景来源版本。用户在 Blender 中修改场景后，即使旧 GLB 字节尚未变化，相关导出、导入和验收证据也会失效。专家调度、权限、预算、后台任务和运行回放继续使用现有实现。

## 动作声明与执行

契约在 `core/ruojing/runtime/actions.py` 定义，由 `ToolRegistry.register(..., contract=...)` 绑定到实现，工具名必须与契约名一致。参数 schema 仍由工具的 Pydantic 参数类型生成，避免两份定义不一致。

每个契约声明能力要求、前置条件、效果和可选的结果类型。成功结果在归档或截断之前按结果类型校验；缺少必需字段返回 `ACTION_RESULT_INVALID`，已经发生的操作不会自动重做。效果字段是供规划器阅读的语义，不能据此自动产生验收通过记录。

| 动作 | 关键约定 |
| --- | --- |
| `build_parametric_model` | 需要本机 Blender；返回 `asset_id`，几何和视觉检查仍分别判定 |
| `blender_rt_start` | 需要启用实时通道；新窗口启动前使旧来源版本失效，复用已有连接保留版本 |
| `blender_rt_see` | 捕获与本地修改互斥；成功观察可恢复未知状态，视觉分析期间版本改变则拒绝发布当前结论 |
| `blender_rt_do` | 执行前登记新版本；未确认成功、失败、超时或取消后保持 `unknown` |
| `blender_rt_plan` | 仅精确的 `catalog` 操作免除失效；其余操作按可能修改场景处理 |
| `blender_rt_export` | 导出前后核对真实场景版本，编辑模式返回 `SCENE_EDIT_MODE`；保存 GLB 结构检查报告及 `creation_source`，未执行的几何/预览检查标为 `not_run` |
| `import_asset` | 源文件必须存在；返回 `asset_id`、`path`、`source_sha256`，模型导入保存实际复制字节的来源记录 |
| `check_model_delivery` | 按工程交付清单测量 GLB，保存版本与报告；没有运行引用证据时保留待验证状态 |
| `engine_validate / engine_run / engine_export` | 需要引擎实现对应操作及模型导入保持有效；成功结果包含工程 `revision` |
| `play_game` | 模型导入保持有效；产生带版本的试玩记录，记录存在不等于断言通过 |
| `report_qa / report_experience` | 提交通过结论时再次核对模型依赖，继续执行原有证据检查 |

声明 `MODEL_DELIVERY.json` 的工程还会在 `engine_export` 和最终通过结论前核对几何及运行交付证据。旧工程可用 `install_model_delivery_runtime` 安装本地 Web 加载观测模块。格式与检查边界见[模型资产交付契约](asset-delivery-contracts.md)。

每次模型采样前，工具 schema 按角色授权、制作路线和本机能力过滤；执行时重新检查能力。配置检查不联网、不启动 Blender，也不保证实时通道已连接。连接和目标平台的详细先决条件继续由适配器验证。没有契约的已有工具保持原行为。

`read_project.creation_state` 包含紧凑的动作契约 `actions`、模型导入状态 `model_imports`、场景来源 `scene_sources` 和待恢复资产的动作序列 `recovery`。制作人可查看适用于当前引擎的专家动作目录；目录不授予制作人这些工具的调用权限。Python 调用方可通过 `registry.contracts(ctx, names)` 获取完整参数及结果 schema。

## 模型导入来源与版本

模型导入记录保存在项目内部 `runtime/model_imports.json`，schema 为 1。每个规范化目标路径记录资产 id、源文件路径、目标路径和实际复制内容的 SHA-256。实时导出附带的 `creation_source` 另存为可选的 `origin`，绑定通道和导出时的来源版本。图片和其他非模型资产保留原导入方式。

记录使用现有存储锁和原子文件写入；先保存 `pending`，复制完成后保存 `copied`。输入版本冲突保留旧绑定；中途写入失败或进程中断保留未完成标记，不会变成成功记录。重新读取目标后可重试导入，内容相同的复制仍然幂等。

读取状态时比较真实源文件、导入副本和记录哈希：

- `current`：三者一致，且已绑定的场景来源版本仍有效；仅证明这些依赖关系有效。
- `stale`：源文件或目标副本发生变化，需要重新导入。
- `source_changed`：已绑定的实时场景来源版本改变，需要重新导出并导入新资产。
- `unknown`：源文件缺失、无法读取、复制状态、场景操作结果或近期场景观察无法确认。
- `pending`：复制结果尚未完成持久化确认。
- `removed`：已完成导入的目标文件被删除，此依赖停止参与检查；任务要求的必需文件仍由原验收机制检查。

有效依赖及其当前状态参与 `Storage.game_revision()`。因此即使工程中的副本没有改动，源文件或已绑定的场景来源版本改变也会使旧的引擎检查、试玩和 QA 证据过期。已有引擎服务入口在执行前后核对导入有效性；过期依赖返回 `ASSET_IMPORT_STALE`。旧实时导出再次导入时返回 `SCENE_EXPORT_STALE`，不能靠重复复制同一份 GLB 恢复有效状态。历史恢复到与当前导入绑定不同的模型副本时，同样需要核对并重新导入。

引擎、试玩和验收只刷新仍参与依赖检查的导入记录所绑定的实时来源。资产库中尚未导入的模型，以及目标文件已删除的完成导入，不会因 Blender 离线而阻止无关工程检查。项目概览仍显示相关场景来源；观察失败时概览可以返回，来源状态显示为 `unknown`。

没有导入记录的旧工程保持原来的版本算法，不会被追认为已经验证来源。旧模型下一次通过 `import_asset` 导入后才建立记录。

## 实时场景来源与恢复

`core/ruojing/creation_sources.py` 管理操作日志和最近观察，保存在数据根目录的 `runtime/creation_sources.json`，schema 仍为 1，新增可选的 `scene_observation`。它位于各项目目录之外：多个项目使用同一个 Blender 后端地址时共享来源版本，项目 B 的修改也会使项目 A 对该通道的导出失效。通道键由后端地址散列产生；公开快照不包含其他项目的 id。

来源版本是 UUID，由若境工具修改或观测到的场景变化更新。导出绑定保留兼容的 `kind: "blender_live_tools"`；已有真实观察的公开快照使用 `scope: "blender_live_scene"`。状态只有三种：

| 状态 | 含义 |
| --- | --- |
| `ready` | 受追踪操作的结果已确认，且已绑定的真实观察仍在有效期内；导出时继续核对版本和模式 |
| `editing` | 本服务仍持有正在执行的修改操作；开始时旧导出已经失效 |
| `unknown` | 操作失败、中断、重启后没有对应的本地执行者，或真实观察失败、过期；不能据此导出或继续修改 |

修改、截图捕获和导出按通道互斥，冲突返回 `SCENE_BUSY`。日志在派发修改或启动新 Blender 窗口之前写入；失败或取消不会把记录写成成功。服务重启后遗留的 `editing` 按 `unknown` 读取。新的 Blender 窗口建立新的来源版本；复用健康连接不改变版本，也不自动清除此前的未知状态。

### Blender GUI 观察

Bridge 插件在 Blender 主线程注册依赖图更新、撤销、重做和文件载入回调，并在现有计时器中检查活动场景、文件路径、当前帧及模式。它只在本地记录身份和事件计数，独立于需要用户同意的操作遥测，不会因此启用遥测。

实时后端通过 `GET /scene/state` 调用插件的 `get_scene_revision`，返回 `schema: 1`、`scope: "local_gui_events"` 及以下字段：

| 字段 | 含义 |
| --- | --- |
| `session` | 场景观察器每次启动生成的新 UUID，可区分重启或重新连接 |
| `scene` | 当前场景的 `session_uid`，旧版 Blender 回退到场景指针 |
| `revision` | 本地场景事件计数 |
| `file_generation` | 文件载入或文件路径变化的代际计数 |
| `mode` | 当前编辑器模式，用于导出前检查 |
| `scene_name / frame / reason` | 场景名称、当前帧及最近变化原因 |

若境比较 `session / scene / revision / file_generation / mode`；任一项改变即更新来源 UUID。场景名称和当前帧变化通过插件的事件版本反映。读取 `/scene/state` 会访问插件，但不捕获图像、不登记 UI watcher、不写命令轨迹，也不会重置 `/health` 使用的空闲静默计时。

`core/ruojing/modeling/scene_observer.py` 在应用生命周期内默认每 **2 秒**轮询，同一服务内串行采样，后台避开在途操作。实时工具、导入、引擎操作、试玩和验收还会在相关动作边界主动刷新，因此 CLI 调用不依赖后台轮询才发现变化。

成功观察在当前服务实例内的有效期为 **10 秒**。进程重启不会继承磁盘记录的观察时效；观察失败或过期时来源显示 `unknown`。重新获取有效观察可恢复仅因时效造成的未知状态，但普通计数查询不能清除失败写入留下的未知状态。

Bridge 命令前后刷新依赖图，命令执行区间内的事件不重复算作 GUI 修改，避免截图、临时相机或导出使自身结果失效。若境自己的修改仍由工具操作日志计数。捕获或导出前后若版本不同，返回 `SCENE_CHANGED`，不把中途产生的文件登记为当前有效资产。编辑模式下返回 `SCENE_EDIT_MODE`，需退出编辑模式后再导出。

### 未知状态恢复

恢复已有未知场景时，`blender_rt_see` 在诊断、取帧前后通过 `/health` 确认 `ok: true` 和布尔值 `blender_quiet: true`。该字段使用后端的在途计数及 0.8 秒静默期，读取它不会发送 Blender 命令、触发截图或登记界面在线状态。忙碌、缺少字段或协议不匹配时不能恢复；旧后端需要更新并重启。成功取得并保存截图后恢复 `ready`，观察本身不增加来源版本。

写入已经完成、随后场景观察失败或被取消时，持久化状态仍设为 `unknown`；后续轮询成功也不能将其自动确认。调用方需先观察恢复，避免因为没有收到完整回执而重复执行已经发生的修改。

视觉模型分析在捕获结束后执行。此期间允许下一次修改，但保存的报告带有截图来源版本；版本改变则返回 `SCENE_CHANGED`，保留旧报告并要求重新观察，不把旧截图结论登记为当前观察。

恢复过期导入的顺序由 `read_project.creation_state.recovery` 给出：

1. `blender_rt_see` 观察并确认当前场景。
2. `blender_rt_export` 取得新的 `asset_id`，其元数据、检查报告和工具结果均带来源版本。
3. `read_file` 读取已有目标，取得当前文件版本。
4. `import_asset` 导入新资产，然后重新运行、试玩和验收。

若只是文件副本变化且场景来源仍有效，恢复序列只需读取目标并重新导入。目录列出动作不等于自动执行这些动作，也不会自动生成通过的验收证据。

### 升级已有连接

需要同时更新若境核心、实时后端和 Blender Bridge 插件。已有后端需重启；已有 Blender 窗口需加载新版插件并重新连接，单纯复用旧连接不会替换已加载的插件。缺少 `/scene/state` 或返回旧协议时会报告 `SCENE_STATE_UNKNOWN`，不会把健康检查成功当作场景版本已确认。重新连接产生新的观察会话，依赖旧会话的实时资产需重新观察、导出、导入和验收。

## 当前范围

本期跟踪导出的模型资产文件、若境实时工具操作，以及 Blender GUI/依赖图事件、撤销/重做、场景切换、文件重载和观察器会话变化。这是事件版本，不是全场景内容哈希。其他 Bridge 客户端在命令抑制区间内的同步修改，以及没有触发所监听 Blender 事件的外部文件修改，仍不保证被发现。旧导出缺少 `creation_source` 时仍仅按文件依赖处理。

通道协调依赖单个 `Storage`／服务实例的锁和在途所有者；当前不提供多个服务进程间的操作互斥，也不把不同 URL 自动识别为同一物理 Blender。来源记录本身不证明模型已经被游戏场景引用、外观符合需求或玩法有趣。可通过新增的[模型资产交付契约](asset-delivery-contracts.md)声明规格，使用 `check_model_delivery` 与 Web 试玩观测验证几何及运行引用；外观和玩法仍需独立检查。

仍参与检查的实时导入依赖在离线或观察过期时显示未知，相关交付操作需重新确认来源。当前没有将实时来源冻结为离线快照的入口。

当前没有新增自动计划编译器、第二套调度器或独立 SDK。长任务继续由已有专家循环和任务图编排。模型来源校验会读取关联文件内容，大型模型的散列成本需结合真实工程进一步评估。

## 验证

在 `core/` 执行：

```text
python -m pytest tests/test_scene_observer.py tests/test_creation_sources.py tests/test_creation_actions.py tests/test_blender_gui.py tests/test_runtime_snapshots.py -q -p no:cacheprovider
node scripts/verify_blender_idle.mjs ../.validation/blender-idle
python scripts/verify_creation_pipeline.py --output ../.validation/creation-pipeline
python scripts/verify_live_scene.py --output ../.validation/live-scene --blender D:/Blender5/blender.exe
```

第一条使用明确标注的合成适配器验证实时生命周期，不打开真实 Blender GUI。第二条验证真实 Node HTTP 路由，使用隔离的合成 addon 地址与在途计数，检查空闲状态且不虚报界面在线。

后两条需要本机 Blender、Node.js 和 Edge/Chrome，创建隔离集成工程，不调用模型或付费服务。`verify_creation_pipeline.py` 验证参数化宝箱 GLB 与文件依赖；`verify_live_scene.py` 启动实际 Blender GUI，在 Bridge 命令之外通过主线程计时器执行编辑器操作，验证场景变化、失效、重新导出/导入及实际浏览器加载和点击。后者保留真实截图，视觉回复适配器明确声明未做视觉语义评审；它不代表物理人工操作、外观质量或完整玩法验收。`--blender` 应替换为本机路径；添加 `--observe-only` 可仅验证 GUI 观察链路。

验证记录见[动作契约验证](evidence/creation-actions-20261103.md)、[工具来源验证](evidence/creation-sources-20261103.md)和[真实场景观察验证](evidence/live-scene-observation-20261103.md)。

设计参考用户提供的 `jiuwensymbiosis/api/decorators.py`、`api/world_state.py` 和 `docs/zh/explanation/architecture.md` 中的共享动作契约、能力过滤和观测优先原则。本实现未复制上游代码，也未添加其运行依赖。
