# 真实游戏团队流程验收

日期：2026-10-11。基于前序上下文优化与会话恢复，实现并验收一个真实模型生成的小游戏，覆盖规划、制作、进程强制重启、QA 发现故障、自动修复、回归与交付。

## 结果

使用用户指定的 `gpt-6-astra` 完成《星际配对》：12 张卡片、6 对图案、45 秒计时，支持键盘与触屏、暂停、胜负、重开、成绩保存和音效降级。第二轮团队任务及后续独立浏览器验收通过。

| 指标 | 实际结果 |
| --- | --- |
| 团队运行 | `completed`，2026-10-11 14:57:10 至 15:06:36（北京时间） |
| 模型请求 | 56 次，包含规划、专家、修复、QA 和总结 |
| 已确认模型用量 | 输入 658769、输出 17184 Token；仅此轮，未估算费用 |
| 核心强制重启 | 1 次，进程 38928 → 61076 |
| 工程师恢复 | 原会话恢复 1 次；已完成的 design 任务完成时间保持不变 |
| QA | 首轮 `passed=false` → 工程师修复 1 次 → 回归 `passed=true` |
| 持久日志 | 7 个会话，82 个工具调用，校验和通过，无重复调用标识或未完成调用 |
| 浏览器 | 11 组检查通过，未捕获到 JavaScript 异常或 console.error |
| 后端回归 | 318 项通过，83.45 秒 |

结构化记录：[团队结果与日志核对](agent-game-workflow-result.json)、[浏览器结果](agent-game-browser-result.json)。这些文件只收录验收数据，未复制会话提示和工具正文。API Key 仅通过隔离进程环境传入，未写入源码、项目设置、日志或导出包。

## 本次修复的运行时问题

首轮探索在完成前主动停止，不计为验收成功；现场保留在本地隔离目录。它暴露了两个实际问题：

1. 制作人要求只读 QA 产出 `QA_REPORT.md`，但 QA 没有写文件工具。现在制作人可看到专家实际工具清单；`submit_plan` 会拒绝只读 QA 的文件产出要求，并提示改用 `report_qa`。角色说明同步明确这一约束，新增测试验证拒绝与纠正后接受。
2. 策划单次长输出触及 6500 Token 上限，原错误提示只说响应未完整结束。现在 `incomplete/model_length` 明确说明本批工具未执行，并提示分次写入或调整输出上限；策划提示要求先写简洁骨架，再按章节补充。截断工具参数仍不执行。第二轮验收配置使用 12000 Token，并明确限制 GDD 长度；没有修改用户的模型设置。

涉及 `core/ruojing/runtime/agent.py`、`team.py`、`tools/builtin.py`、`roles/producer.md`、`roles/designer.md`，相应回归位于 `test_agent.py`、`test_team.py`、`test_qa_checks.py`。

## 重启与修复如何验证

`core/scripts/validate_game_workflow.py` 创建隔离项目和独立 Uvicorn 核心进程，调用真实 Team、工具、引擎与模型。任务并发设为 1，确保故障注入时没有其他专家执行工具。

工程师第一次写入文件成功、结果与下一次推理检查点落盘后，控制器直接终止核心进程，跳过正常关闭，再启动新的核心。生产 `Team.restore()` 从持久日志恢复。同一工程师会话的 26 个工具调用均只记录一次开始和完成；所有会话共 82 个调用，设计任务没有重做。

首次 QA 开始前，验收夹具向页面加入真实抛错脚本 `src/acceptance-fault.js`。QA 实际执行 `engine_validate`、`engine_run`、`read_runtime_errors`：静态检查通过，但运行发现 `ACCEPTANCE_FAULT`，因此提交失败并指定 web_engineer 修复。系统自动安排 `fix1_web_engineer` 和 `qa1`；工程师移除引用及脚本，QA 对修改后的版本重新运行检查并通过。这是受控故障注入，没有伪造引擎错误或 QA 结果。

日志核对使用生产 `SessionJournal` 读取并校验每条记录，检查每个调用 key 的开始、完成恰好配对且无重复。这验证本次持久边界的恢复行为，不声称覆盖所有外部副作用的恰好一次执行。

## 独立交互验收

QA 专家当前工具只支持源码检查与加载冒烟，其报告明确没有完成交互测试。随后使用 `core/scripts/verify_memory_game.mjs` 和独立 Chromium 补充以下检查：

- 开始界面、12 张未知牌和可访问名称；Enter 与空格激活、重复选择同牌不重复计步。
- 暂停冻结倒计时；错配时暂停也冻结盖牌等待，继续后保持未结束的等待。
- 注入 DOM blur/focus 事件：失焦暂停，返回不自动恢复；这不是操作系统窗口切换测试。
- 通过实际点击学习可见牌面，再完成全部六对；错配期间第三张不能翻开。本次胜局出现 2 次错配。
- 胜利结算、胜后重开清零、等待真实 45 秒触发失败，没有替换游戏时钟或快进虚拟时间。
- 刷新后胜局记录保持；390×844 视口触屏翻牌，无横向溢出，重开按钮在视口内，卡牌触控区域至少 44×44。
- 在加载前使 localStorage 读取和 AudioContext 构造抛错，页面显示降级提示，仍可开始、翻牌、重开。

脚本只读取页面可见状态和标签，不读取牌组内部数据或修改游戏状态。键盘与触屏经 CDP 原生输入通道发送；暂停与环境故障按上述方式注入。调试验收脚本时补全了 Enter 的字符事件，并等待 ES module 初始化完成后再断言刷新后的记录；游戏源码未为通过外部测试而调整。

已查看桌面、手机及胜利截图，卡牌、HUD、操作按钮和中文提示均完整可读。

![桌面游戏](agent-game-desktop.png)

![手机游戏](agent-game-mobile.png)

![胜利结算](agent-game-win.png)

## 交付和复现

[下载《星际配对》源码包](star-pairs-game.zip)。包内仅 6 个游戏文件：`GDD.md`、`index.html`、`style.css`、`src/main.js`、`src/audio.js`、`src/storage.js`。已检查 ZIP 完整性，并在结构化结果中记录文件与压缩包 SHA-256；不包含测试服务、浏览器数据、会话日志或设置。

解压后在游戏目录运行 `python -m http.server 8080 --bind 127.0.0.1`，浏览器访问 `http://127.0.0.1:8080`。页面使用 ES modules，需要 HTTP 服务。

复现团队验收时，在终端环境中提供 `RJ_TEST_URL`、`RJ_TEST_MODEL`、`RJ_TEST_KEY`，从 `core` 执行下列命令；输出目录须为全新目录，浏览器路径指向本机 Chromium：

```powershell
python -B scripts/validate_game_workflow.py --output .test-tmp-game-new --browser '<Chromium 路径>'
node scripts/verify_memory_game.mjs --game '<输出项目的 game 目录>' --browser '<Chromium 路径>' --output .test-tmp-browser-new
```

第一步会调用付费模型，最多 65 次请求、30 分钟；只有验收子进程清除代理环境变量，以免受本机未启动的代理影响。第二步不调用模型。浏览器输出目录也应独立，以隔离成绩和浏览器状态。

完整后端回归使用 `python -B -m pytest -q -p no:cacheprovider --basetemp <新的工作区临时目录>`，318 项通过，有一条已有的 Starlette/httpx 弃用提示。本轮未修改产品前端；前序 17 项前端测试与生产构建结果见[会话恢复记录](agent-recovery-validation.md)。

## 验收边界

本轮是一个小型 Web 游戏样本，不代表所有引擎或复杂项目都通过。移动测试为 Chromium 设备与触屏模拟，尚未覆盖实体手机、屏幕阅读器、200% 缩放、不同浏览器或真实音频听感。OS 失焦、断电与未知外部副作用恢复仍需各自场景验证；本轮强制重启发生在已持久化的安全边界。

此轮上下文没有触发摘要或溢出恢复；这些能力的真实摘要及可控超限验证见[上下文验收](agent-context-validation.md)与[恢复验收](agent-recovery-validation.md)。当前交付不包含按角色模型路由、运行中追加指令或子代理派生。
