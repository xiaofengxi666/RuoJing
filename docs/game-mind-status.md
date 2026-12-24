# GameMind 功能对照

在项目的 **GameMind** 页可以先组合玩法并验证教学关，另存为独立项目后录制、回到失败前修改判定、复跑并记录设计实验。参见[创作实验指南](game-mind-studio.md)和[项目迭代流程](iteration-workflow.md#gamemind-智能中枢)。

## 界面与操作

![GameMind 主面板，包含四项常用工具、七个创作实验、开发方向与项目知识](screenshots/game-mind/studio-overview.png)

深色主题和手机布局可参见[手机上的轨迹示范](screenshots/game-mind/orbit-mobile.png)、[规则推演](screenshots/game-mind/predicate-mobile.png)、[授权前核对分身统计](screenshots/game-mind/calibration-mobile.png)与[纪录片剪辑](screenshots/game-mind/documentary-mobile.png)。

| 想解决的问题 | 操作与实测截图 |
| --- | --- |
| 改参数可能破坏哪条体验锁？ | Web 项目点[预查影响](screenshots/game-mind/tuning-impact.png)，查看读取位置、判定阈值与回归预期，按需生成评审草稿。 |
| 换模型后，哪一步还能看到它？ | 进入[资产与实测](screenshots/game-mind/mind-assets.png)，核对源文件、几何预算和[动画标记](screenshots/game-mind/mind-motion.png)。点击实测关联，查看[本版截图、状态变化和帧预算](screenshots/game-mind/mind-evidence.png)。 |
| 多人改完如何决定能否合入？ | 关联调参任务在[批准前冻结分工和接口](screenshots/game-mind/tuning-contract.png)，在副本集成并重放体验锁。展开[各轮结果](screenshots/game-mind/tuning-integration.png)可查看责任角色、改动文件和未发布原因。 |
| 这款游戏能暂停、调参和推演吗？ | 选[检查共创接入](screenshots/game-mind/coplay-check.png)，核对当前 Web 版本的五项启动结果。 |
| 同一步为何失败？ | 同步操作后[全部暂停](screenshots/game-mind/coplay-pause.png)，点「推演 A 版规则」，在[实验副本](screenshots/game-mind/coplay-rule.png)修改条件后复跑。 |
| 哪一步开始出现差异？ | 在[试玩时光机](screenshots/game-mind/branches.png)跳到首次差异，逐步比较两条路线。 |
| 哪些输入改变了状态？ | 在[世界模型](screenshots/game-mind/world.png)搜索字段，检查上下游关系和实测记录。 |
| 调高跳速会跳过平台吗？ | 在[世界模型的规则推演](iteration-workflow.md#用规则推演比较两组参数)里比较两条轨迹，核对源码条件。还可试算固定伤害、击杀时间和资源消耗。 |
| 改参数能改变结局吗？ | 在[平行宇宙](screenshots/game-mind/parallel.png)向三版发送相同操作，比较同一步的状态值。 |
| 下次改版会保留这个结果吗？ | 选择要保留的字段并复验，保存后在[体验锁与回归](screenshots/game-mind/regression.png)核对条件，改版后重新运行回归。 |

## 十二项功能

| 提案 | 当前可用范围 | 使用边界与后续工作 |
| --- | --- | --- |
| 01 平行宇宙 | 已接入调参和状态读取的 Web 游戏可同步或独立试玩原版与候选，定位首次差异，对两个参数进行四组对照、复验和保存 | 跨版本任意组合美术、代码和玩法规则 |
| 02 游戏时光机 | Web 和已导出网页的 DSL 可[按毫秒重建](screenshots/game-mind/predicate.png)，停在输入间隔或按住期间，接管 A 或 B，修改 B 的参数或条件并用同一输入推演 | 从头录制最多重建 180 秒、512 次输入。按固定时钟从入口重放，不能序列化任意引擎内存 |
| 03 示范式开发 | [拖动画轨迹](screenshots/game-mind/trajectory.png)，反求初速度、加速度或跟随率，可映射调参表、在游戏副本测量误差并保存或撤销 | 支持匀速水平跳跃、二维恒加速度和固定目标跟随。实测需要坐标与实时调参接口 |
| 04 因果调试 | [检查未满足条件](screenshots/game-mind/counterfactual.png)，回到判定前，免除、反转条件或改用任一满足。核对三份副本、判定次数与首次观测差异 | 需要游戏声明等价的布尔判定，未执行的规则不会作因果结论。不解析任意脚本 |
| 05 玩法发明 | 按体验关键词组合三种候选，淘汰无解、无操作通关、重复单一输入获胜、缺少选择或机制无效的组合，可单独试玩并另存 | 搜索范围限于内置机制和步数上限。可解性不能证明趣味性 |
| 06 玩家数字分身 | [按授权统计校准](screenshots/game-mind/twin.png)，从画面与音量信号持续探索，记住本版的视听变化，沿已走过的路线返回未尝试分支 | 局末读取可选的胜负标签。动画可能影响画面聚类，模拟不能推算真人留存 |
| 07 逆向关卡 | [按 2 至 6 个教学目标求解](screenshots/game-mind/lessons.png)，可跨冰面、步行、翻灯、换轨，同关组合取印、必要等待与收益取舍，检查前关已知解法 | 按明确目标词编译。未覆盖任意教学要求，实际学习效果需真人检验 |
| 08 游戏基因库 | [自由组合十种机制](screenshots/game-mind/genes.png)，可[逐关附加机制](screenshots/game-mind/mixed-course.png)，列出依赖、所需状态、验证方法和触发路线 | 组合仅在兼容玩法中生效。扩展机制需要同时提供规则、画面和验证 |
| 09 体验锁 | 状态、变化方向和页面文字可复验。录制结束后可为速度、冷却时间等[选取数值和绝对容差](iteration-workflow.md#录制手感和节奏指标)，重放通过后保存为回归基线 | 无法从任意主观描述推导目标值。是否顺手、节奏是否合适仍需真人判断 |
| 10 自适应游戏导演 | [预览并安装本地 Web 模块](screenshots/game-mind/adaptive.png)，按本局失败原因和次数提示、调参、发送节拍和其他倍率建议。玩家可只看提示或关闭 | 默认关闭。游戏需报告结局，联动建议需要游戏确认并执行 |
| 11 设计经验引擎 | [同路线对照两个版本](screenshots/game-mind/experiment.png)，保存场景、修改、边界、作者判断和反例，可自愿在本机跨项目共享与检索 | 旧版重建限 Web。相同作品或相同工程版本不重复计入支持数，判断仍由作者确认 |
| 12 自动纪录片 | [自动编排并剪辑](screenshots/game-mind/documentary.png)创意、原型、检查、失败、修改和成品，导出带诊断的离线 HTML 或 720p WebM | 画面取自可核验截图或重新抽帧，缺材料时标注。视频为静音字幕版，依赖浏览器编码支持 |

## 架构与共创

- **语义模型**已连接画布、参数、操作、状态和基线。[Godot 场景对照](iteration-workflow.md#原生-godot-场景对照)可比较一条主路线与最多两条指定路线的节点属性，仍需提前写明操作和观测点。
- **真人验证**可使用[试玩流程与空白记录表](studies/human-playtest/README.md)，分别检验体验锁、玩家分身和逆向关卡。自动化复测只提供操作与状态证据。
- **求解与验收**已有基于本地规则的计划推荐、路线搜索、参数对照和部分验收预算预留。跨任务动态选择求解器、按体验假设持续做对照实验，仍需要创作者参与。
- **共创**可在平行宇宙中示范、暂停点选，带着原版操作进入时光机，返回后再选择和锁定结果。新版 Web 启动模块提供编辑暂停。旧项目和自定义时钟请先[检查接入](game-mind-studio.md#检查共创接入)。平行试玩进入时光机使用近似回放，界面会列出可观测差异。参见[四款历史作品的迁移验证](studies/mind-coplay-20261215/README.md)。

相关实现包括[项目计划](../core/ruojing/game_mind.py)、[世界模型](../core/ruojing/world/model.py)、[输入分支](../core/ruojing/playtest_branches.py)、[共创](../core/ruojing/co_play.py)、[参数融合](../core/ruojing/fusion.py)、[回归基线](../core/ruojing/project_baselines.py)、[逆向布局](../core/ruojing/design_levels.py)、[机制求解](../core/ruojing/mechanics.py)、[玩家分身](../core/ruojing/twin_search.py)、[设计经验](../core/ruojing/design_experiments.py)和[纪录片](../core/ruojing/documentary.py)。
