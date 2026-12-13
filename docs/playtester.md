# 游戏体验官

游戏体验官是 Web 游戏的只读试玩角色。它通过真实浏览器输入、观测状态、截图与视觉评审发现「没有脚本错误但玩不通」的问题，并把已证实故障交给工程师修复。它不保证游戏一定有趣。

## 制作流程

制作 / 高质量打磨 → 游戏体验官 → QA。体验官报告 blocker/major 后，团队安排修复 → 再次试玩 → QA；使用已有修复轮次预算。缺失报告属于未完成，进入原有重新规划流程。旧运行不强行插入新阶段；新 Web 专家团和新团队快照自动补齐体验官。也可单独选择体验官检查已有 Web 项目。

界面检查以 GDD 的「界面与交互规格」或本轮委托的 UX 细则为准（安全区、触控热区、首屏引导、文字对比度）。问题负责人：GDD 规格 → `designer`，专项流程/焦点规格 → `ux_designer`，专项路线/恢复规格 → `level_designer`；实现不符合规格 → 对应引擎工程师；UI 素材 → `artist`；特效遮挡或过强 → `vfx_engineer`；手感与判定时序 → `motion_designer`；音频模块 → `sound_designer`。

新专家团运行按[本次制作验收清单](task-acceptance.md)选择适用范围：资产/演出不自动注入完整游戏试玩，Web 游戏/增量按 `web_coverage` 指定设备和流程；默认保持以下两个设备的五项覆盖。同轮后续体验任务会核验此前体验报告引用的场景，只有实际打开新页面才使用本任务的试玩额度。

## 自动回归预检

体验官在首次请求前收到按设备整理的缺项和已有证据：正向玩法断言、真实输入、截图评审、必需的试玩与视觉验收项。预检只读最多 12 个历史场景，简报上限 1100 字符，超出会明示省略。预设截图不能代替真实操作，`unchanged` 和自检不补足正向玩法覆盖。画布建议仅用于标出清单中的相关编号，不产生证据。

`report_experience(passed=true)` 会重新核验全部冻结场景，而不是信任简报。`evidence_ids` 只填本任务记录；若所有要求已有可复用证据，可以留空。系统先找本任务的同版本结果，包括失败记录。Web 默认还可使用同一运行、同一验收清单、同一工程版本、同一设备及场景的先前成功记录，须通过报告、原始截图、录制帧和关联图片校验。关闭 `reuse_regression_playtests` 后不跨任务复用。显式 `play_game` 始终打开新页面。

旧截图缺评时须在本任务重拍并调用 `review_playtest`，不能拿历史 ID 修改原报告。若提交时已经自动重跑且只缺设备截图评审，错误提示给出可直接送审的本任务记录 ID。未结视觉问题仍须逐项复验。体验报告的 `regression_receipts` 按实际采用的证据 ID 记录本任务首次取得该回归结果的方式，自动重跑保留原因；它不改变原始报告或充当通过凭据。

工程在试玩中或报告后改变，会使证据失效。最终交付再次核对内容摘要。服务恢复保留试玩记录与体验报告；已确认的视觉请求用量不会因恢复工具结果而重复计数。

## 工具与证据

- `play_game`：每次使用独立 Chromium 浏览器配置与空存储。desktop 为 1440×900，关闭触摸模拟；mobile 为 390×844，开启单点触摸模拟。支持键盘按住（方向键、空格、回车、Esc、左 Shift、全部字母键与数字键）、鼠标左键点击与右键按住、触屏点击/拖动、等待与观测。`key` / `click` / `wait` 步骤可用 `hold` 同时按住最多 3 个键：这些键先按下约 0.1 秒再执行本步，本步结束或失败后都会松开，这 0.1 秒计入操作时间。不开放 Ctrl、Alt、Meta 和 Tab，避免触发浏览器行为或移走焦点；手机仍是单点触摸。单场景最多 40 步、操作等待总计不超过 60 秒，浏览器工作阶段最多 90 秒，每任务最多 12 个场景。
- `expect`：检查真实观测值是否符合预期；`changed` 比较本步操作前后。状态字段不存在、值未变化或断言失败都不能当作通过。Canvas 可读取工程师提供的无副作用 `window.__ruojingInspect()`；DOM 游戏可以检查实际页面文字。详细协议在 [Web 引擎规范](../core/ruojing/engines/guides/web.md)。
- `framing`：在需要核对取景的关键帧上声明最多 4 个目标，例如 `{"action":"inspect","label":"转回营地","capture":true,"framing":["camp_crystal","reticle"]}`。只列此刻需要入镜的目标；转开镜头后可以只检查准星。游戏通过同步只读的 `window.__ruojingFraming(id)` 提供投影点。展开试玩记录的「镜头取景」可核对视口、投影范围和原图。贴边、越界或无法判断只作提示，不代替玩法断言、模型绘制证据或遮挡检查。
- `review_playtest`：读取本任务实际截图，通过已配置的视觉模型检查引导、可读性、遮挡、触控布局和可见反馈。辅助请求含排队限时 60 秒，最多输出 1800 Token，用量进入任务账本。
- `report_experience`：通过需要当前版本桌面、手机的实际输入，两种设备分别具有 start / controls / progress / ending / restart 成功断言，并有各自的截图评审。blocker/major、缺失记录、失败记录和旧版本记录会阻止通过。没有运行条件时可以提交未通过报告及具体原因。

每个场景最多保存八张截图，保留最终或失败画面。JSON 记录含操作、实际观测、断言、运行错误和截图索引；后续视觉评审也写入该记录。任务详情展示结果、建议与未验证项，可查看截图、下载完整记录。证据位于项目 `runtime/playtests/`，不进入游戏源码导出，不计入普通缓存清理。

`play_game` 返回给模型的文本是这份记录的精简视图，完整内容仍在 `report.json` 和任务证据中。精简视图不回传模型刚提交的场景参数、报告地址以及性能采样的说明、环境和原始指标；截图列出文件名、标签、步骤序号、不超过 240 字符的状态快照和按需采集的 `framing`；通过的断言只列 step、label、actual，未通过的断言保持完整；`interactable` 为 true 的控件省略由它隐含的可见性与命中字段（透明度不为 1 时保留），不可交互的控件保留全部诊断。错误、被阻止的输入、失败时的控制台日志和最后观测的状态不变。实测依据见 [Token 对照记录](token-efficiency.md#2026-11-15-试玩修正的真实对照与-play_game-结果精简)。

控件观测保留矩形，并增加实际可见性、祖先透明度乘积、pointer-events、禁用状态、中心点是否在视口内和实际命中元素；`interactable` 汇总这些检查。selector 操作在目标隐藏、禁用或被遮挡时返回诊断，避免向模型报告仅有尺寸的“正常按钮”。坐标操作仍按实际位置派发，需结合位置、得分等状态断言判断结果。手机按住方向键后必须验证玩家确实移动，计时器继续运行不能证明触控有效。

选择器匹配多个节点但恰好只有一个可交互时，使用该节点，例如结算弹窗盖住工具栏的同名「重开」。多个可交互节点仍拒绝歧义，需用明确 id，或显式设置 `selector_index` 选择当前可交互候选（从 0 开始）；索引越界和没有候选均失败。默认不任意选择第一个。

启用制作探针时，若同一步真实触摸的 `pointerdown` 与后续 `click` 使用相同指针、命中有不同 ID 的控件，且触摸断言失败，`checks[].touch_retarget` 会列出 `pressed`、`clicked` 和修复提示。例如方向键切到结算后，浏览器把同一次触摸的点击派给新出现的重开按钮。先检查控件交替和事件监听，不要放宽结算断言。探针只观察，不拦截输入、不新增失败条件；无 ID、同一控件或脚本派发的点击不据此诊断。

操作前对暂未就绪的目标最多等待 1 秒；已有可交互候选时的歧义或越界索引立即失败。初始及每次操作后的观测也会为控件及其祖先的一次性动画、过渡最多等待 1 秒，避免把弹窗淡入的瞬间当成透明或过小按钮。循环动画不进入这个等待；等待用尽会在完整记录留下 `control_settle_timeouts`，仍按实际可见性、命中与状态判断。

暂停、结算后的负向输入检查使用 `expect.operator="unchanged"`。若目标预期会禁用或被结算层挡住，可显式设置 `allow_blocked=true`，且必须同时提供 click/touch、selector 和 state/unchanged 断言。工具记录 `blocked_inputs` 和阻止原因，等待后仍核对真实状态；该步骤不派发输入，不计入 `input_actions`。目标可交互时仍真实操作，若状态改变则失败。缺失或歧义目标不能通过此选项放行；负向 unchanged 断言也不能补足 start / controls / progress / ending / restart 的正向覆盖。

失败后应先核对预期值与需求、实际路径是否一致。例如从 `(0,0)` 沿右、右、下、下到 `(2,2)` 是四步，不能因脚本误填三步而改坏游戏计数。

完整记录中的 `console_logs` 保存近期控制台输出（包括 log / warn / error），每条包含 `level`、`text` 和自浏览器调试连接建立起的 `elapsed_ms`。最多保留最近 50 条，每条文本最多 500 字符，总文本最多 8000 字符，超限时移除最早记录。仅在试玩失败时将这些日志附入 `play_game` 的工具响应；断言失败、操作或加载超时也保留已采集日志。普通日志和警告不会单独导致失败，`console.error` 仍计入运行错误。

`report_experience` 自动重跑场景失败时，拒绝通过的摘要也包含对应的近期控制台日志和完整报告地址，避免自动回归丢失诊断线索。

场景包含 `source="state"` 断言时，页面加载、资源准备及受控视觉初始化完成后，会在执行任何场景步骤前检查 `window.__ruojingInspect` 是否可调用。缺失时直接返回实现提示，保留已采集日志，不继续点击或等待。只有文字断言或无状态断言的场景不要求该接口；异步初始化须在开始时设置 `window.__ruojingReady=false`，完成后改为 `true`，避免将未准备好的页面提交预检。探针存在不代表字段齐全或数据可信，仍需逐步断言和实际输入证据。

首版按模型编排的短场景回放操作，再读取结果和截图调整下一次场景；不保留跨工具调用的连续浏览器会话，也不是逐帧观察和决策的实时玩家。

除 Web 与 DSL 网页产物外，已通过 `engine_export(target="web")` 导出 `build/web/index.html` 的 Godot 项目同样支持调用 `play_game` 与 `review_playtest`；未导出 Web 版前会明确提示先导出或改用 `engine_validate` 执行 `ruojing-playtest.json` 脚本检查。试玩页亦支持真人录制键鼠操作并经隔离浏览器重放验证后一键冻结为 `PlayScenario` 回归基线（`POST /api/projects/{pid}/playtest-baselines/record`）。

## Web 规则离线回放

《山间邮差》提供 Web RJ-Env v1 试点。`src/rules.js` 导出同步的 `createEnvironment(config)`，浏览器将同一工厂创建的独立仿真实例挂在 `window.__rj`。`reset(seed)` 用 uint32 种子开局，`step({action}, dt)` 按秒推进，`observe()` 读取当前观测。套件把 `actions` 的每一项传入 `action` 字段，模板接受 `up`、`down`、`left`、`right`、`boost` 和 `wait`。小于 `1/30` 秒的步长会累积，直到推进一次玩法更新。`window.__ruojingInspect()` 读取真人正在操作的局。

从 `core` 目录用 `simulate` 回放模板随附的投递与超时路线。

```powershell
$game = 'ruojing/game_starters/tpl_00000000d311/game'
python -m ruojing.playtest_cli simulate --game $game --suite "$game/playtests/rj-env.json"
```

`check_game_rules` 同样接受带 `environment: "rj-env"` 的套件。`step_seconds` 缺省为 `1/60`，模板按 `1/30` 执行路线。`expect` 读取终态观测，可断言 `result`、`score`、`states.cleanShortcuts` 或 `events.0.type`。事件列表属于最近一次步进，超时路线因此停在结算当步。QuickJS 对开局和每步观测做两次完整重放并比较 SHA-256。离线套件提供玩法规则证据，设备输入和画面继续用 `play_game` 验收。

## 历史重跑与文件依赖

在 `core` 目录可统计一份或多份若境数据档案。命令在内存中重建运行索引，逐次核对执行事件和保存的试玩报告。`--details` 给出成对的证据 ID、两个工程版本及可验证的文件差异。

```powershell
python -m ruojing.playtest_cli audit-reruns --home "$env:APPDATA\若境" --details
```

独立回放支持记录浏览器请求的文件、服务器实际发送的字节摘要，以及 CDP 精确覆盖率中执行过的脚本。对已编译的 DSL 工程，`--game` 可指向包含 `export/web/index.html` 的工程根目录。对固定种子的场景，修改文件并重新构建后，`impact` 会逐份报告列出改动和需要重跑的原因。

```powershell
python -m ruojing.playtest_cli run --game ../my-game --scenario ../scenarios/desktop.json --output ../evidence/desktop --trace-dependencies
python -m ruojing.playtest_cli run --game ../my-game --scenario ../scenarios/mobile.json --output ../evidence/mobile --trace-dependencies
python -m ruojing.playtest_cli impact --game ../my-game --report ../evidence/desktop/report.json ../evidence/mobile/report.json
```

`unchanged` 表示文件摘要相同，`unaffected` 表示该次回放只遇到了其他路径，`rerun` 表示需要重新采样。全局文件、新增或删除文件、来源与导出副本不一致、采集不完整、旧报告或失败场景都会要求重跑。分析结果用于选择独立实验的回放范围。运行时交付仍核验当前工程版本的验收证据。

## 场景导出与跨版本重放

命令行功能沿用 `PlayScenario`，不增加任意脚本执行接口。从已通过的完整 `report.json` 导出定义后，可以纳入版本管理；资产的 `schema_version` 当前为整数 `1`。也兼容原有直接保存的场景 JSON。

在仓库的 `core` 目录运行（路径替换为本机实际位置）：

```powershell
python -m ruojing.playtest_cli export --report ../evidence/passed/report.json --output ../scenarios/restart.json
python -m ruojing.playtest_cli run --game ../my-game --scenario ../scenarios/restart.json --output ../evidence/revision-b
python -m ruojing.playtest_cli compare ../evidence/revision-a/report.json ../evidence/revision-b/report.json
```

导出文件只保存场景及来源版本/证据编号，不携带旧通过结果；来源字段用于追踪，不是签名或真实性认证。导出拒绝覆盖已有文件。重放输出目录必须全新且位于游戏源码目录之外，每次重新采集输入、断言、日志和截图，并记录当前源码摘要；运行期间源码变化会判为失败。源码摘要按存储层的路径及文件内容计算，排除依赖、构建产物、VCS 元数据和链接。

重放报告标记为 `standalone_playtest` / `evidence_scope=standalone`，不会自动导入当前 Agent 的验收证据。当前提供 CLI，尚无前端的导出/加载按钮。`--browser` 可显式指定 Edge/Chrome 路径；省略时使用现有发现逻辑。运行通过返回退出码 `0`，试玩失败为 `1`，输入/文件错误为 `2`；性能比较是否可比由 JSON 的 `comparable` 表示。

## 性能和临时目录诊断

完整试玩报告的 `performance` 记录输入与等待期间的性能采样。Web 成品任务选中性能验收时，任何一次至少 200 ms 的主线程长任务都会使该次试玩失败，双端还需各有 60 帧有效采样。只选音频等专项时，报告也保留相同的实测数据，供专家定位问题。

定位开局卡顿时，先区分三段时间。`first_contentful_paint_ms` 是从导航到浏览器首次绘制内容，`bootstrap_ready_ms` 是到新版 `bootstrapGame` 完成初始化，两者不能相加。`start_response_ms` 从按下算到首次观测到开始断言的值变化，只记录通过且有变化的 `start` 输入。若游戏在抬手触发 `click`，这段时间包括脚本按住按钮的时间；它不是显示器像素延迟。缺少对应观测时不填数值。

`max_long_task_step` 是最长任务所在步骤。`max_long_task_forced_layout_ms` 和 `max_long_task_audio_context_ms` 分别记录落在该任务内的最大单次脚本强制布局和若境合成器创建音频上下文的耗时，不累加、不代替浏览器门槛。后者来自新版合成器的计时标记，不能用来推断其他音频库的耗时。若创建耗时占主导，可在资源加载时尝试 `await audio.prepare?.()`，开始按钮仍负责 `startMusic()`。用新浏览器配置重复同一路线，比较就绪、首个动作、静音和恢复；不要把预热期间的耗时忽略掉。

采样从初始观测后开始，在 CDP 隔离执行上下文中观察 `requestAnimationFrame`。最多保留最后 300 个帧间隔，给出平均值、最近秩 P95、超过 50 ms 的间隔数。少于 60 个间隔标记为样本不足。长时稳定性和真实玩家帧率需在目标设备另测。报告还记录 JS 堆内存字节数、Task/Script 时长增量（秒）及布局与样式重算次数增量。

采样初始化及结束各限时 3 秒，单独计时，不挤占玩法阶段的 90 秒预算。不支持或采样失败会留下原因，仍保留玩法结果及清理流程。环境记录包含主机标识摘要、系统、架构、浏览器版本及默认无头渲染模式；正常 `run_scenario` 没有强制使用 SwiftShader，冒烟探测的附加软件渲染参数不能套用于所有试玩。

`compare` 要求两次均通过、帧样本足够、固定相同 seed、场景定义和视口/截图条件相同，以及记录的环境相同。满足条件也只输出诊断差值，不设置自动通过阈值。请在稳定负载下重复运行，同一 seed 不能固定浏览器调度、动画或物理时序。

`profile_cleanup` 记录每次临时浏览器配置目录是否移除；失败时记录有界的文件数、已统计字节及访问错误，并将清理问题附入工具摘要。以下命令只读盘点系统临时目录中匹配 `ruojing-play-*` 的目录，也可用 `--root` 指定统计根目录：

```powershell
python -m ruojing.playtest_cli profiles
```

最多报告 200 个目录，每个目录有遍历上限；权限错误或截断时大小是不完整统计。匹配目录可能属于活跃浏览器，时间戳也不能证明可安全删除，因此不自动清理历史目录。

Web 校验与发布包导出还会提示项目 HTML/JS/CSS 源码中的 TODO 注释、`console.log`、`debugger` 和 `__dbg`，最多列 30 处。这是启发式扫描，排除依赖、构建目录及常见字符串/模板示例；不覆盖全部 JS 语法，也不将命中直接判为失败。约定的未完成 PART 注释仍阻止校验和发布包导出。

## 运行条件与边界

安装后端依赖（包含 `websockets>=15`），配置 Chromium/Edge/Chrome 路径；不需要安装 Playwright 或另外下载浏览器。视觉模型须支持图像输入，并与当前 LLM 服务地址兼容。缺少浏览器、视觉模型不可用或无法确认核心玩法时会明确留下未通过结果。

试玩使用仅提供工程文件的独立只读 HTTP 来源，不暴露创作 API。浏览器保留自身沙箱；页面通过 CSP 和请求过滤限制为本地游戏资源，禁用弹窗、下载、表单提交与工作线程，拒绝目录越界和链接。手动预览、创作 API 鉴权与文件访问边界另见 [本机创作安全边界](creator-security.md)，这不等同于公网多用户身份系统。

状态快照是游戏提供的观测数据，必须结合源码、实际输入和截图判断。给断言标注一个检查领域不能证明覆盖全部玩法；体验官提示词要求使用与目标相关的断言，禁止改状态、直接调用胜利函数或测试后门。该机制不构成对恶意游戏伪造状态的形式化证明。

基础结算可验证胜利或自然失败，未覆盖的胜利路径、暂停/恢复、连续多局、特殊关卡、音频、长时性能和真实玩家乐趣仍需按实际覆盖范围列入未验证事项，不能从基础通过推断全面验收。真人反馈仍是判断趣味性和手感的重要依据。

## 已确认玩法事件

在规则完成结算时分配递增的 `seq`，并在 `window.__ruojingInspect()` 返回 `event_seq` 和最近最多 32 条连续的 `events`。例如纸翼撞树后的快照包含 `{"event_seq":1,"events":[{"seq":1,"event":"tree_hit"}]}`。新一局可以清空事件列表，序号继续递增。

步骤可写 `"expect":{"area":"feedback","source":"event","path":"tree_hit","value":1}`。试玩器统计本次输入开始到完成之间的新事件。把次数设为 0 可验证挥空时没有命中；序号重置或发生历史截断时，本步证据不足。
