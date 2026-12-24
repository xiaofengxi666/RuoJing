## 调用 ruojing_game_balance

用固定路线比较一个数值。先说明目标是通关还是提分，报告每个候选的来源、得分、胜负和未通过的原因。推荐前检查复验状态。

### 试用

发送 `{"action":"demo"}`。内置《星灯接力》按“聚光、充能”两回合演算。聚光提供 4 分，原版充能 2 分，合计 6 分通关。充能降至 1 分会失败，升至 3 分时得 7 分。这个算例只演示规则和筛选，不使用真实模型、工程或浏览器。

### 本机 Web 项目

在宿主 Python 环境安装[若境源码](https://atomgit.com/xiaofengxi/RuoJing)的 core 包，提供 ruojing.client.CoreClient。使用同时提供 game-tuning 和 play-exploration 接口的 Core。宿主通过 RUOJING_CORE_URL 连接本机服务，默认 http://127.0.0.1:8765。由用户在宿主环境设置 RUOJING_AUTH_TOKEN，禁止在对话、截图或项目文件中提供凭据。

1. 准备已读取 tuning.json、可用 __ruojingInspect() 报告状态的 Web 工程。在若境用浏览器完成一次可重复的路线。使用 `{"action":"inspect","project_id":"prj_example"}` 查询参数、版本、体验快照及 team_available。将示例编号换成用户的项目。
2. 确认游戏参数和目标。experiment 会保存试验记录，更新最近一次探索。source 可选 check 仅跑原版、local 本地相邻刻度或 swarmflow 双路并行提案。首次优先使用 check。可用 route_id 指定一条已存在的路线。将下面两处占位符原样替换为 inspect 返回的两串摘要。

```json
{"action":"experiment","project_id":"prj_example","parameter_id":"energy_reward","goal":"score","source":"local","expected_revision":"<expected_revision>","expected_snapshot":"<expected_snapshot>"}
```

3. 使用 swarmflow 前确认用户已在 Core 配置 agent-core、独立解释器和模型，并已明确同意模型费用及传送数值约束和结果。仅此时填写 confirm_model=true，token_budget 可设 2048 至 16000，默认 4096。minimal 走最小改动，contrast 探索对照方向。两路可能已并发发出，预算无法约束供应商最终账单。缺少回执或用量超限时保留原版。
4. goal=win 时原版已胜则保留。提分按合格候选得分从高到低选择，同分或通关目标优先最小改动。工具调用 Core 独立复跑原版、候选及全部现有回归路线。只有 verified=true 才能建议采用，并列出 guard_count。没有回归路线时只验证该条路线。遇到超时先 inspect 查记录，版本变化重新检查，禁止盲目重试。插件不调用应用参数的接口，最终由创作者在若境决定。

[若境配置与复验方法](https://atomgit.com/xiaofengxi/RuoJing/blob/main/docs/openjiuwen-integration.md)
