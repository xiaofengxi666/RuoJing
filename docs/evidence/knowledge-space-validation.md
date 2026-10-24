# 个人知识空间升级验收

日期：2026-10-15。范围：跨文件/来源相同正文去重、自动主题目录与文档关联、结构与可访问性引用检查、飞书指定文档、掘金作者最近文章、真实模型对照评测。

## 实现与边界

| 用户要求 | 实现 | 验证边界 |
| --- | --- | --- |
| 跨文件、跨来源去重 | 相同正文与适用范围合并展示和检索，多出处与独立版本保留 | 保留底层记录；相似但不相同的正文不自动融合 |
| 主题与文档关联 | 规则主题目录、关键词相关文档、内部引用关系及阅读跳转 | 规则分类；没有 LLM 自动改写或图谱界面 |
| 引用校验 | 出处清单/哈希、文档 ID/标题/保留版本、相对路径、章节、引用定义、外链状态 | 不判断事实或版权真实性；动态章节、未采集目标及权限限制明确标记未确认 |
| 掘金作者 | 公开作者分页、置顶去重、可配 1–100 篇最近文章、窗口外保留 | 最近 1 篇文章真实采集与重复采集通过；不回扫全部历史 |
| 飞书 | 自建应用令牌、手填令牌、docx、wiki 转 docx、采集前后 revision 检查 | 接口模拟和真实前端通过；尚未获得真实飞书授权凭据 |
| 游戏任务真实评测 | 三轮 14 次真实调用、独立桌面/手机浏览器验收、采集成本计入；第三轮规范只在知识库 | 第三轮开启组 3/3、关闭组 1/3，开启组实际读到目标规范；每组每题 1 次且 token 未更少，不宣称稳定提升 |

使用入口及权限配置见 [使用说明](../knowledge-sources.md)。完整模型结果见 [对照评测](knowledge-model-comparison.md)。

## 自动回归

升级实现时的完整联合回归：**197 passed，1 skipped**。2026-10-15 补充评测报告与读取统计修复后的同范围回归：**199 passed，1 skipped**，新增覆盖见 `test_knowledge_benchmark.py`，复核过程见 [对照评测](knowledge-model-comparison.md)。跳过项为 Windows 无权限创建真实符号链接，没有计为通过。

联合命令（从 `core` 执行）：

```powershell
python -B -m pytest -q tests/test_knowledge_space.py tests/test_knowledge_feeds.py tests/test_public_http.py tests/test_knowledge_benchmark.py tests/test_knowledge_remote.py tests/test_knowledge_sources.py tests/test_library.py tests/test_project_memory.py tests/test_rollout.py tests/test_team.py tests/test_context.py tests/test_benchmark.py -p no:cacheprovider --basetemp=.test-tmp-space-workspace --tb=short
```

新增覆盖跨来源去重后的独立停用/删除、范围隔离、编辑分裂、冻结版本和别名搜索/读取、多出处、缩进不被错误去重、主题与引用关系、内部版本/路径/锚点/脚注、同名歧义、校验过程中版本冲突、外链续检、DNS 固定连接、TLS 域名保留、私网/组播/本机重定向拒绝、外链大小和重定向上限，以及掘金分页失败和飞书修订竞争/权限失败/凭据隐藏。

同一工作区并行引入了新项目的工作空间隔离，默认关闭全局知识/记忆/自定义技能。5 项旧的共享资料测试一度因该前提变化失败，现已让这些测试和知识 UI/后续评测夹具显式开启所需共享，保留生产隔离规则；不放宽原有断言。另验证了作者文章退出采集窗口后旧冲突仍显示，以及评测中采集成本只摊销一次、未知 usage 不伪装成节省、产物验收与任务完成分别统计。

前端 `npm test`：45 passed。`npm run build`：TypeScript 和 Vite 构建通过。

## 浏览器与实网

`core/scripts/verify_knowledge_ui.mjs`：12 组完整流程通过，JavaScript 异常 0，控制台错误 0。使用生产前端、真实来源管理/API/版本保存、隔离本地文件、远端 HTTP 与模型替身；不是实网飞书授权验证。最终记录来自 `.validation/knowledge-browser-1792062289083/`，见 [浏览器结果](knowledge-space-browser-result.json)。

检查包含现有来源/冲突/定时/任务开关回归，飞书凭据表单、掘金作者窗口配置、相同正文展开/合并、按主题筛选、多出处阅读、失效内部引用与外链可访问状态，以及 390px 手机布局。截图已查看确认。

![多出处合并阅读](knowledge-merged-desktop.png)

![结构与外链检查](knowledge-citations-desktop.png)

![手机飞书配置](knowledge-feishu-mobile.png)

`core/scripts/verify_knowledge_public.py` 在独立存储中实网读取掘金作者 `413072099914717` 最近 1 篇，得到文章 `7480925394184601634`。重复同步未新增版本；公开链接 DNS 固定连接访问也通过。未调用模型、未使用账号，见 [实网结果](knowledge-author-live-result.json)。

此前的 GitHub/指定掘金文章实网结果仍见 [原来源验收](knowledge-sources-validation.md)。AtomGit 与飞书尚待真实账号授权验证；浏览器收藏、知乎、头条、图谱和智能体自动改写保持后置。
