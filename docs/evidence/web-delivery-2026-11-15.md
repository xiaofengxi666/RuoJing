# Web 原型交付改进：验证与交付记录

日期：2026-11-15。范围为用户确认的五项：双修订、未发送草稿、创建／上传持久幂等、统一交付状态及显式验证、测试与 CI。产品与架构说明见 [Web 交付闭环](../web-delivery.md)。

## 实际解决的问题

1. 工程文件和模型来源各自变化时，历史文件比较与验收失效不再混为一谈；恢复文件后必须重新验证，旧记录保持原样。
2. 项目聊天文本、原始附件 File、试玩记录和运行中补充草稿保存到本地。异步恢复不覆盖新输入，成功响应不清除后续编辑；真人确认和高风险权限不从草稿中恢复。
3. 创建与上传在副作用前保存稳定身份，响应丢失、Core 重启后重试沿用原 ID。内容冲突、资源删除／改变或收据损坏时保守拒绝，不覆盖、不复活资源。
4. 项目页、试玩、预览和发布采用统一当前交付判定。单智能体产物也可明确启动一次固定版本的试玩及 QA，失败后查看证据并生成可编辑修复需求。
5. 为上述行为补充跨模块和独立反例；浏览器 CI 无条件执行，缺浏览器视为失败。实际验证同时修复 Windows 保存模板时捕获到的短时目录重命名拒绝，持续拒绝仍报错并清理半成品。

## 验证结果

环境：Windows，Python 3.12.8，Node.js 24.14.1，本机 Microsoft Edge；全部测试使用隔离数据，没有调用付费模型、修改用户数据库、安装或升级依赖。

| 检查 | 最终结果与证据 |
| --- | --- |
| 后端相关回归，24 个测试文件 | **403 passed**，181.99 秒；报告 `.validation/web-delivery-regression-final.xml` |
| 前端全部现有测试 | **263 passed**；日志 `.validation/web-delivery-tests.log` |
| TypeScript／生产构建／离线动画采样器 | `npm --prefix web run build` 通过，随后 `npm --prefix web run typecheck` 通过；构建日志 `.validation/web-delivery-build.log` |
| 真实浏览器交付流程 | `passed: true`；`.validation/delivery-journey-complete/delivery-report.json`，9 个流程检查点（含两次预算暂停后继续） |
| 桌面与 390px 的真实草稿交互 | **8 项通过**；`.validation/delivery-journey-complete/drafts/drafts-report.json`，实际 IndexedDB 和 File 字节，页面／控制台错误断言通过 |
| 独立复核 | 18 项策略反例已包含在上述 403 项中；另独立运行模板锁及原失败用例 4 项通过；最终复核无未解决阻断问题 |
| CI 配置 | YAML 解析、69 个不重复且存在的后端路径、浏览器作业无跳过条件检查通过；未在 GitHub runner 上实际执行 |
| 差异检查 | `git diff --check` 通过；仓库未配置统一 Lint 命令，未声称 Lint 通过 |

这不是全量后端或桌面安装包认证。不同阶段的定向回归与独立复核有重叠，不把它们累加成额外覆盖数。唯一常规后端警告来自现有 Starlette TestClient 对 httpx 的弃用提示，本轮未升级该依赖。

最终后端命令（仓库根目录）：

```powershell
$env:PYTHONPATH = "$PWD/core"
$env:PYTHONDONTWRITEBYTECODE = '1'
.\.venv\Scripts\python.exe -B -m pytest core/tests/test_team.py core/tests/test_agent.py core/tests/test_subagents.py core/tests/test_acceptance.py core/tests/test_creation_modes.py core/tests/test_history.py core/tests/test_iteration.py core/tests/test_creation_actions.py core/tests/test_creation_delivery.py core/tests/test_gallery_publication.py core/tests/test_rollout.py core/tests/test_steering.py core/tests/test_run_token_budget.py core/tests/test_verification.py core/tests/test_verification_policy_review.py core/tests/test_revision_contract.py core/tests/test_creation_requests.py core/tests/test_run_index.py core/tests/test_project_locations.py core/tests/test_attachments.py core/tests/test_api.py core/tests/test_game_templates.py core/tests/test_project_memory.py core/tests/test_visual_review.py -q -p no:cacheprovider --basetemp=.validation/web-delivery-regression-final --junitxml=.validation/web-delivery-regression-final.xml
npm --prefix web test
npm --prefix web run build
node core/scripts/verify_delivery_journey.mjs --browser 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe' --output .validation/delivery-journey-complete
```

本机沙箱内启动 Edge 的 CDP 握手超时；相关真实浏览器测试在允许启动本机浏览器的宿主环境完成，未将超时记录当作通过。复跑时请更换测试输出目录，保留已有证据。

## 实际运行与对照

浏览器通过生产配对界面进入隔离 Web 工程，先确认“尚未验证”，再在 UI 显式固定默认检查清单。实际桌面／手机模拟操作通过后，项目显示“所选范围验证通过”；文件修订及 `creation_mode`、`production_route`、`expert_roles`、`generation_options` 保持不变。

随后通过真实验证 API 固定带行为编号的清单。Chromium 在桌面用键盘、手机模拟用触屏完成开始 → 右、右、下、下 → 胜利 → 重开 → 继续移动，对每一步核对实际状态。预算不足时经恢复接口明确提高总预算，继续同一运行与清单。

| 对照操作 | 实际结果 |
| --- | --- |
| 丢弃已完成的创建、上传及任务提交响应，再重启 Core 并重试 | 项目、附件、创作运行及验证运行 ID 均保持不变；报告包含两个不同 Core 实例及 PID，确认实际重启 |
| 将重开按钮改成空操作 | 旧验证变为 `stale`；新验证发现真实重开断言失败并显示 `failed`，保留修复需求，源码保持破坏后的内容 |
| 恢复按钮实现并重新验证 | 新运行通过，允许导出当前固定版本 |
| 解压导出 ZIP、停止 Core、启动独立静态站 | 实际开始、移动至胜利、重开成功；`release.json` 保留范围与版本，未包含私人验收目标 |

同毫秒旧成功／新失败、跨聊天、墙钟回拨、同毫秒多次恢复、停机期间编辑、必要人工评审、损坏／回退计数、权限注入和结构损坏收据由后端反例覆盖。运行中补充草稿已接入与状态测试；本次浏览器草稿专项主要覆盖聊天附件和试玩记录，未专项覆盖真实模型执行期间的补充发送。

截图、受控示例 ZIP 位于 `.validation/delivery-journey-complete/`：`verification-desktop.png`、`verification-mobile.png`、`independent-export.png`、`site.zip`。这些是本机验收产物，不属于仓库发布包；CI 上传截图和 JSON 报告，不上传隔离数据或会话凭据。

两点设计收益已在操作层证明：**证据与文件分离**可在相同文件或来源变更下诚实撤销当前通过；**草稿到持久提交**可在切页、刷新与响应丢失后继续原意图且保持资源身份。尚无真实用户任务耗时、留存、模型成功率或费用节省的量化结论。

## 发现后修复的问题

- 独立反例发现同毫秒和墙钟回拨时，按时间／随机 ID 选取状态会误留旧通过。新增持久项目提交序号；历史恢复边界改沿 `parent_id` 审计链判断。
- 早期联合回归为 399 通过、2 失败。宿主诊断捕获 `GameTemplates.create` 临时目录重命名的 `PermissionError [WinError 5]`；加入与既有原子文件写入相同的有上限重试。新增临时锁和持续拒绝测试后，最终同组 **403 项全部通过**。只确认了 OS 拒绝重命名，未确认持锁者身份。
- 验收脚本曾在重复等待已退出的进程时卡住，且 Windows 仅停止启动器不足以证明 Core 重启。脚本改为清理整个隔离进程树，检查 Core 实例与 PID；最终流程退出码为 0 并保存成功报告，进程核查无残留测试 Core。

## 修改范围与关键文件

| 范围 | 关键文件 |
| --- | --- |
| 文件／证据修订、历史与恢复 | `core/ruojing/storage.py`、`history.py`、`history_api.py`、`iteration.py`；`HistoryPanel.tsx`、`UndoRunButton.tsx` |
| 统一判定及只读固定验证 | 新增 `delivery.py`、`verification.py`、`verification_api.py`、`admissions.py`；接入 `app.py`、`run_index.py`、`runtime/team.py`、`agent.py`、`tools.py` |
| 状态展示、修复需求与公开溯源 | 新增 `VerificationPanel.tsx`、`verification.css`；接入 `ProjectView.tsx`、`PlayPanel.tsx`、`PublishDialog.tsx`、`api.ts`、`types.ts`；后端 `preview.py`、`publishing_api.py`、`gallery_api.py` |
| 草稿和附件 | 新增 `drafts.ts`、`useDraft.ts`、`permission-preference.ts`；接入 `TeamPanel.tsx`、`ComposerAttachments.tsx`、`IterationPanel.tsx`、`SteeringComposer.tsx`、`ComposerPermissions.tsx` |
| 创建／上传幂等 | 新增 `creation_requests.py`；接入 `storage.py`、`app.py`、`web/src/App.tsx`、`creation-recovery.ts`；模板发布锁修复位于 `game_templates.py` |
| 验证与 CI | 新增修订、验证策略、幂等测试及 `serve_delivery_acceptance.py`、`verify_delivery_drafts.mjs`、`verify_delivery_journey.mjs`；更新 `test_game_templates.py`、`.github/workflows/offline-regression.yml` |
| 使用说明 | `README.md`、`CHANGELOG.md`、`docs/web-delivery.md`、`creation-recovery.md`、`project-history.md`、`composer-controls.md`、`api.md` 及本文 |

工作区原有以及其他任务并行修改的模型窗口、基准、用量、CLI/MCP 等代码保留，不作为本轮新增能力或验证成果。没有 Git 提交、数据迁移、公开部署、消息发送或安装包重建。

## 未完成、限制与下一阶段

- 显式验证仅 Web；桌面／手机为真实 Chromium 和尺寸／触屏模拟，未验证物理手机、macOS／Linux 或 Tauri WebView。
- 模型决策与视觉回复受控，未验证真实模型质量、审美、趣味性或长时间稳定性；程序通过不等于产品达到生产标准。
- IndexedDB 受容量、站点清理与同源访问影响；不提供应用层加密、跨设备同步或多人草稿合并。旧运行没有提交序号，无法恢复其同毫秒真实顺序。
- 持久收据及历史快照没有自动清理；不明副作用采取 409 核对策略，可能需要人工检查。持续磁盘权限拒绝仍会失败。
- 本轮没有目标用户访谈及量化收益测量，没有新参考图标准完整编辑器，没有公网部署和远端 CI 成功记录。

下一阶段优先让目标创作者完成一轮真实 Web 原型修改和验收，记录重复输入、冲突核对与修复完成的操作成本；在明确预算下补充少量真实模型验收，再根据观察决定视觉标准编辑和收据维护的优先级。
