# 个人知识来源验收

日期：2026-10-15。范围：本地 Markdown/TXT、GitHub、稀土掘金、AtomGit 适配、手动/定时增量同步、停止采集、来源使用开关、单次任务开关、冲突处理、来源追溯及固定版本扩展索引。

本文保留最初来源功能的验收范围；同日后续的飞书、掘金作者、去重、主题与引用升级见 [知识空间升级验收](knowledge-space-validation.md)，真实模型结果见 [游戏对照评测](knowledge-model-comparison.md)。

## 自动回归

从 `core` 运行，使用隔离临时目录和受控模型，未调用真实付费模型：

- `test_knowledge_remote.py`、`test_knowledge_sources.py`、`test_library.py`、`test_project_memory.py`、`test_team.py`、`test_context.py`、`test_rollout.py` 联合回归：151 passed，1 skipped。命令：`python -B -m pytest -q tests/test_knowledge_remote.py tests/test_knowledge_sources.py tests/test_library.py tests/test_project_memory.py tests/test_team.py tests/test_context.py tests/test_rollout.py -p no:cacheprovider --basetemp=.test-tmp-knowledge-final --tb=short`。
- 跳过的是创建真实符号链接的用例，当前 Windows 进程没有创建权限；没有将其计为通过。
- 前端 `npm test`：45 项通过；`npm run build`：TypeScript 与 Vite 构建通过。
- 本次修改的已跟踪文件通过 `git diff --check`；Git 仅提示仓库既定的 Windows 换行转换。

覆盖：UTF-8/BOM/换行规范化、默认草稿、发布状态保留、哈希增量与重启、长文分页与多余页面归档、人工修改和删除冲突、源文件与知识再次变化时拒绝过期确认、缺失文件重新出现、停止与恢复单文件同步、来源暂停使用但继续更新、项目/专家/引擎过滤、扫描限额、提交失败回滚、扫描期间人工修改，以及仅有扩展索引时专家可实际调用搜索和读取。

固定版本测试覆盖：知识删除后重建 Library 仍可读取冻结正文、读取记录保留版本、正文校验失败明确报错。既有任务恢复、上下文压缩和专家团测试同时通过。

远端测试覆盖：GitHub 分支解析及固定提交/子目录读取、AtomGit 全量分页、UTF-8/Base64、掘金正文/代码/引用提取和评论变化幂等；截断、重复分页、缺失字段、限流、重定向、异常编码与登录页面不会被当作空来源提交。验证令牌不出现在接口响应、错误或任务快照。调度测试覆盖到期、重启补做一次、失败后延迟下一轮、停止自动同步和取消不提交部分结果。关闭本次知识库后，实际专家请求中没有检索/读取工具，Skill 仍存在。

## 浏览器验收

执行 `core/scripts/verify_knowledge_ui.mjs`，使用生产构建、真实创作端鉴权、隔离文件夹和无界面 Edge。沙箱内浏览器调试连接超时后，在获准的沙箱外环境完成验收。

10 组检查通过，JavaScript 异常和控制台错误均为 0，详见 [浏览器结果](knowledge-sources-browser-result.json)。最终产物来自 `.validation/knowledge-browser-1792058738171/`。

检查了来源创建、默认草稿、重复同步不新增版本、已发布资料检索、关闭任务使用后继续同步、手工修改冲突、采用源文件保留历史、缺失文件暂停使用、保留并停止同步、重新纳入同步、移除来源归档而保留原始文件，以及原有知识阅读和任务引用显示。390px 宽度下页面没有横向溢出。

新增检查通过真实表单分别添加 GitHub、掘金和 AtomGit，经过实际采集适配器导入，验证令牌不回传；配置每 15 分钟同步后推进隔离时钟，确认定时运行与界面刷新。项目任务输入区关闭知识库后提交任务，运行记录没有知识正文/目录/索引或读取记录。远端 HTTP、时钟和模型为测试替身；来源管理和运行 API、版本保存及生产前端均为真实代码。

![网络资料来源](knowledge-remote-desktop.png)

![手机网络资料来源](knowledge-remote-mobile.png)

![桌面资料来源](knowledge-sources-desktop.png)

![冲突处理](knowledge-sources-conflict.png)

![手机资料来源](knowledge-sources-mobile.png)

## 实网验证及边界

使用独立测试存储，无用户令牌、无真实用户项目，也没有修改远端资料。结果见 [实网记录](knowledge-remote-live-result.json)。

- GitHub `octocat/Spoon-Knife`：公开仓库 README 导入成功，出处固定到提交 `d0dd1f61b33d64e29d8bc1372a94ef6a2fee76a9`；重复采集未新增版本。
- 掘金 `https://juejin.cn/post/6844904116339261447`：公开文章正文采集成功，分为 3 篇，重复采集均保持 v1。
- AtomGit：按 [官方认证说明](https://docs.atomgit.com/docs/apis/)、[树接口](https://docs.atomgit.com/docs/apis/get-api-v-5-repos-owner-repo-git-trees-sha/)、[Blob 接口](https://docs.atomgit.com/docs/apis/get-api-v-5-repos-owner-repo-git-blobs-sha/) 实现；模拟接口与表单验收通过。未提供真实令牌，匿名请求曾返回 401，本轮返回 429，因此真实授权仓库导入尚未验证。不能将模拟结果等同于实网通过。

这些结果验证数据和界面流程，不证明真实模型任务通过率、摘要质量或 token 节省比例。不包含飞书、作者主页自动发现、大模型整理或图谱。
