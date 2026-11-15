# 专家团混合模型验证 · 2026-11-15

本次验证使用脚本模型与隔离工程，确认调用路由和现有交付门禁。没有调用真实付费模型，没有据此推断成本、速度或制作质量的优势，也未重建桌面安装包。

## 自动回归

按模块执行后端相关测试，共 330 项通过：

- 混合模式 19 项：设置迁移和严格校验、普通专家团与自动安排路由、选择冻结、QA 修复与能力升级、单次升级上限、轻微问题、固定/自定义/画布流程、专家勾选、规划失败、中断恢复、摘要、并发模型隔离、认证错误和单专家兼容。
- 模型路由、自动安排、能力策略与定价 59 项。
- 专家团、制作模式、计划确认、追加需求、子代理、运行预算、上下文、任务执行、权限、固定版本验证与画布工作流 186 项。
- API、模型 API 与制作方式 66 项。

均在 `core/` 执行，使用短路径 `--basetemp` 和 `-p no:cacheprovider`。完整后端套件未在本次重新执行。

前端 265 项测试全部通过，包含混合配置导入导出、旧备份兼容、无效配置拒绝和升级事件实时回放；TypeScript 检查与生产构建通过。

## 浏览器验收

使用本机 Edge 和生产构建执行：

```powershell
node core/scripts/verify_team_fusion_ui.mjs 'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'
```

脚本在仓库 `.validation/team-fusion-browser-*` 下创建独立数据与浏览器配置，复用受控的模型适配器和真实工程读取、写入、源码验收工具。界面收起悬浮星灵后操作设置，等待聊天草稿恢复后输入。未修改用户设置或访问用户模型密钥。

通过项目：

1. 在设置中填写 `leader-fixture` 与 `economy-fixture`，开启混合模式并保存；刷新后值和开关保留。
2. 390px 手机设置页没有横向溢出。
3. 从专家团界面提交“把配色说明改成蓝色”；实际 `palette.json` 从 red 变为 blue。
4. 请求账本确认 `plan` 使用领导模型、`task:palette` 使用执行模型、`task:final_qa` 使用领导模型，最终状态为 completed。
5. 桌面和 390px 手机运行卡显示冻结的主辅模型，手机运行卡没有横向溢出。
6. 浏览器没有记录脚本异常或控制台错误。

成功的原始记录位于 `.validation/team-fusion-browser-1794744850674/result.json`，包含请求账本与四项检查结果。

![混合模式设置，桌面](team-fusion-settings-desktop.png)

![混合模式设置，手机](team-fusion-settings-mobile.png)

![专家团混合模式完成记录，桌面](team-fusion-team-desktop.png)

![专家团混合模式完成记录，手机](team-fusion-team-mobile.png)
