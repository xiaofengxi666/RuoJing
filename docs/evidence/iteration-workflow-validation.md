# 创作验证与真人试玩验收

日期：2026-10-26。范围：独立创作阶段、本轮验证卡、版本绑定的真人观察与迭代决定，以及可编辑的下一轮任务草稿。

使用方式见 [创作验证与真人试玩](../iteration-workflow.md)。此功能验收后已按用户要求重建桌面安装程序，见 [2026-10-26 打包记录](package-20261026.md)。

## 实现与边界

- 创作阶段独立于制作投入；验证玩法阶段保留必要工程验收，不自动追加独立打磨。
- 验证卡限定 1–3 个必要功能，提交时冻结；专家上下文、运行详情和版本证据保留当时的副本。卡片 Token 上限与全局有限上限取较小值，预算耗尽沿用暂停机制。
- 真人反馈由用户明确确认，绑定实际工程内容摘要；保持重复提交幂等，拒绝制作中、版本已变化、跨项目或伪造来源的请求。停止决定不能同时安排下一轮修改。
- 反馈记录、项目记忆与任务草稿有可追溯来源。保存观察和生成草稿不调用模型；发送编辑后的草稿才启动制作。
- 真人观察不替代 QA，不签署必需 human_review 条目，不自动将未完成运行改为完成。范围约束中的自然语言指令仍需检查计划和结果。
- 浏览器验收使用隔离项目、生产界面和真实本地鉴权接口，任务保持等待且禁用模型调用；这里的夹具观察不是实际玩家反馈，不据此宣称趣味性提升。

## 最终结果

| 检查 | 结果 |
| --- | --- |
| 迭代、记忆、历史、预算、直出、运行快照、API、项目位置、质量、任务验收、工作空间传输回归 | 144 项通过，6 项跳过；保留 1 条现有 Starlette/httpx 弃用提示 |
| 前端完整测试 | 107 项通过，0 失败 |
| TypeScript 与 Vite 生产构建 | 通过 |
| 实际 Edge 浏览器验收 | 4 组通过，0 个脚本记录的浏览器异常 |
| 手机布局 | 390 × 844 视口无页面横向溢出，确认复选框宽度小于 25px；最终截图已目视检查 |

后端回归在 core 目录执行：

    python -m pytest -q tests/test_iteration.py tests/test_project_memory.py tests/test_history.py tests/test_run_token_budget.py tests/test_direct_workflow.py tests/test_runtime_snapshots.py tests/test_api.py tests/test_project_locations.py tests/test_web_quality.py tests/test_acceptance.py tests/test_workspace_transports.py --basetemp ../.validation/iteration-final-20261026c

前端和浏览器检查在仓库根目录执行：

    npm --prefix web test
    npm --prefix web run build
    $env:RUOJING_PYTHON = 'D:\dev\Python3.12.8\python.exe'
    $env:RUOJING_BROWSER = 'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'
    node core/scripts/verify_iteration_ui.mjs

复跑时请替换本机 Python 与浏览器路径，并使用新的临时测试目录。

## 浏览器检查与证据

1. 首页选择的阶段与完整验证卡进入真实运行记录，保留本轮预算，原型阶段没有自动打磨。
2. 试玩页保存观察和决定，后端持久化且没有自动创建任务；手机页面无横向溢出，复选框不挤压确认文字。
3. 从记录生成可编辑草稿，显式发送后，新运行保留原反馈编号、工程摘要和观察内容。
4. 版本历史可查看对应反馈，刷新页面后记录仍存在。

证据目录：.validation/iteration-browser-1793019757801/。result.json 记录四组检查和空异常列表；server.log 保存后端日志；creation-desktop.png、creation-mobile.png、feedback-desktop.png、feedback-mobile.png 保存实际界面。最终手机创建页、手机反馈页与桌面反馈页已目视检查。该目录为本机验证产物，不作为公开发布包。

源码方式运行时应重启后端并刷新前端。此前的旧安装包不会自动包含这些改动；包含本轮功能的新安装包及 SHA-256 见上述打包记录。
