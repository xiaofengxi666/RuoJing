# 游戏工作室技能接入验证

日期：2026-11-03。参考本地 Claude Code Game Studios 1.2.0，接入 6 个中文流程技能，并将技能广场改为按包显示来源、数量及批量操作。

| 检查 | 结果 |
| --- | --- |
| 后端技能包、Library、Skill 演进与导出、Harness 相关回归 | 110 passed |
| 前端全量 Node 测试 | 147 passed |
| TypeScript 与 Vite 生产构建 | 通过 |
| 6 个新增 SKILL.md 格式校验 | 全部通过；Windows 使用 Python UTF-8 模式 |
| 真实 Core + Edge 页面检查 | 9 项通过；隔离数据目录，无模型调用 |
| Python wheel 构建 | 通过；逐文件核对工作室包的 10 个文件与源码一致 |
| 桌面许可生成脚本、浏览器脚本语法检查 | 通过 |

后端测试包括默认关闭、独立批量启停、角色过滤、显式选择与资料读取、停止启用后已有运行快照仍保持原内容。前端与浏览器检查包括同名分类隔离、两个包分别计数、搜索后的启停范围、刷新后持久化，以及 390px 手机视口无横向溢出。浏览器未记录页面脚本或控制台错误。

## 复核命令

在仓库根目录运行后端回归：

```powershell
python -m pytest core/tests/test_skillpacks.py core/tests/test_library.py core/tests/test_skill_evolution.py core/tests/test_skill_distill_usage.py core/tests/test_skillhub.py core/tests/test_harness.py core/tests/test_harness_extensions.py -q -p no:cacheprovider --basetemp=.validation/game-studio-tests
npm --prefix web test
npm --prefix web run build
node core/scripts/verify_skill_pack_ui.mjs
```

浏览器检查使用本机 Edge，首轮沙箱内调试连接超时，最终通过结果来自已批准的沙箱外隔离测试。测试后端与浏览器均由脚本关闭，数据不写入用户的 `storage/`。

## 页面证据

- [结构化检查结果](game-studio-skills-results.json)
- [桌面技能列表](game-studio-skills-desktop.png)
- [手机技能列表](game-studio-skills-mobile.png)

## 验证边界

这些检查证明技能可分发、可管理并能进入运行上下文，不证明真实模型会主动选用或提升游戏生成质量。未执行付费模型任务，未重建或安装 Windows 桌面安装包，也未执行整套桌面许可汇总。技能的文字结论不替代既有运行时验收。
