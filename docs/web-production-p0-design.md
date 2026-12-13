# 若境 Web 游戏制作 P0 改造方案

适用入口是首页创建完整 Web 游戏，包括原创、模板改作和团队制作。P0 想缩短的是从“核心动作已经能玩”到“制作者拿到可信的验收反馈”之间的时间。建议先做契约写入和音频复测，再把一套可选的手感、声音和界面模块接入同一条制作流程。首个验收样品用《冰湖滑行》，检查一次有效右滑能否改变停靠格、播放滑行声，并让玩家看见停在哪一岸。

## 现有工作树给出的三个约束

| 本次核对 | 对实现的影响 |
| --- | --- |
| 读取当前 `game_starters` 的 21 份 Web 清单，其中 16 份引用了同一份 `vendor/ruojing-production.js`。逐份用发行模板读取器验过字节，16 份的 SHA-256 都以 `01cbbb9146b3` 开头。 | 新游戏从独立的 `ruojing-bootstrap.js` 获得聚合接口。旧模板按其清单读取原字节。向共享文件集合登记新名字，只决定从哪里读文件。安装到工程还要走脚手架或成品任务入口。 |
| 用 Node 加载冰湖的实际 `game.step` 和随包调参，只替换 DOM 挂载。在默认参数下连续输入右、右、左、右，位置依次是 **12、12、10、12**，累计滑行数是 **1、1、2、3**。模板只在状态改变时播放事件音。 | 在主路线里机械追加两次右滑，会把一次正常撞岸误判为音效故障。音频复测要能回到可执行动作的局面，还要保护主路线的步数、结局和取样点。 |
| 高档 11 项门槛、非静音、三项生成服务均未配置时，当前 `production_prompt` 为 **1,905 个字符**。历史《冰湖取物》在 1,696,588 Token 时中断，曾同时出现素材标签错配、音频判定顺序问题和 A/B 路线在取样前汇合。当前判定器已接受两种静音顺序。 | 用同一组开关测提示长度，用真实运行测总用量。契约工具能减少字段返工，策略分支是否真的改变玩法仍由独立路线检验。 |

依据来自[模板读取器](../core/ruojing/template_manifest.py)、[冰湖规则](../core/ruojing/game_starters/tpl_00000000100e/game/src/main.js)、[模板输入与发声](../core/ruojing/engines/vendor/ruojing-starters/game.js)、[成品判定](../core/ruojing/game_production.py)。

## 1. 让写契约的一次工具调用给出可操作的回执

在 `tools/game_assets.py` 注册 `save_production_contract(design?, tuning?, assets?, style_en?)`。每次至少给一项，每个给出的文档都是该文件的完整内容。这样策划可以先交付设计，工程师可以在导入素材后补交清单。建议把纯校验函数放到已有契约模型旁，供写入工具和最终检查共用。

| 参数与落盘文件 | 保存时的行为 |
| --- | --- |
| `design → game-design.json` | 复用 `GameDesign`。一起提交了调参，或工程已有合法调参时，立即核对所有 `tuning_ids`。若先交设计，回执列出待绑定项，交付时按实际断言和高潮画面验收。后续只改调参也须回查现有设计。 |
| `tuning → tuning.json` | 复用 `GameTuning`、`parse_tuning` 的类型、范围、唯一 ID 和 32 KiB 限制。在工具入参预处理阶段，沿用 `Decimal(str(x))`，只把与最近刻度相差至多 `1e-8` 个步长的 `value/max` 对齐。回执逐项列出原值与新值。以 0 为起点、0.1 为步长时，`0.30000000000000004` 可存为 `0.3`，`0.34` 返回字段错误。 |
| `assets → game-assets.json` | 复用 `AssetManifest`，用 `ordinary_file` 核对每个槽位的工程相对路径和非空文件。新 P0 槽优先填 `check_id`，旧清单继续支持 `gameplay_label`。已关闭的服务可据已选工程素材或合成方案补写降级说明，回执列出推导内容。实际来源不明时指出需要制作者填写的字段。用户指定静音时跳过音乐与音效的降级要求。 |
| `style_en → STYLE.md` | 在写入时执行现有英文风格说明检查，包括 1,024 字节上限、至少五个英文词及汉字检查。已有角色、配色、轮廓和材质描述可以直接用于生图。 |

**写入顺序。** 在项目存储锁内校验本次输入及关联文件，序列化后按最终字节数检查上限。对每个目标取 `game_file_key` 和该制作会话 `_file_versions(ctx)` 已知的摘要，一次调用 `storage.write_game_files(..., allow_identical=True)`。成功后才更新版本表并为实际变更发出 `file.changed`。遇到版本冲突，返回要重读的文件。已有批量存储会事先检查所有版本，并在写盘中途出错时回滚。[批量写入与冲突处理](../core/ruojing/storage.py) · [现有文件工具](../core/ruojing/tools/builtin.py)

例如，导入冰湖素材后，Agent 可以只提交下面两项。若目标文件已存在并且要改变其内容，沿用现有工具的先读版本流程。

```json
{
  "assets": {
    "version": 1,
    "slots": [
      {"id": "skater", "priority": "P0", "kind": "image", "source": "original",
       "path": "assets/skater.svg", "license": "Apache-2.0", "check_id": "stop_at_bank"}
    ],
    "fallbacks": {"music": "离线模板采用 WebAudio 伴奏。", "sfx": "有效滑行使用方向音效。"}
  },
  "style_en": "Deep teal banks frame pale ice and an apricot courier."
}
```

回执返回已写文件、规范化项、推导的降级说明和待验证引用。错误定位到如 `assets.slots[0].path`。把工具加入 Web 单 Agent、网页工程师和制作此类项目的策划可用工具，按实参映射到四个固定文件，使已有路径权限和任务文件归属规则适用。较大的工具 schema 复用现有按需发现机制，简短提示中给出工具名。[单 Agent 工具装配](../core/ruojing/runtime/creation_policy.py) · [权限](../core/ruojing/runtime/permissions.py) · [工具发现](../core/ruojing/tools/discovery.py)

## 2. 给 `play_game` 增加可重放的音频检查

对可连续拾取的游戏，给拾取操作标上 `purpose="core"`、断言数量变化，并用 `[data-rj-mute]` 或 `#mute` 标记静音按钮。有声音频验收会在主路线中找到第一个按钮可操作、断言通过且确有变化的核心输入，用剩余的一页复测。自定义按钮如 `#toggle` 可填 `"audio_check": {"mute_selector": "#toggle"}`。显式配置可预留复测页，并用从零起的 `core_step_index` 选定动作。

对于冰湖，选择原路线的第一个右滑，在音频检查中增加一条回到起点的操作即可。桌面配置如下，手机把回岸换成 `touch` 命中 `#left`。

```json
{
  "audio_check": {
    "core_step_index": 1,
    "mute_selector": "#mute",
    "rearm_steps": [
      {"action": "key", "key": "ArrowLeft", "label": "回到西岸",
       "expect": {"area": "controls", "path": "position", "value": 10}}
    ]
  }
}
```

1. `record_playtest` 从当次制作策略读取音频门槛与静音要求。正常游戏入口的手写静音步骤优先，漏步会进入诊断。自动识别只使用其他已保存路线预留之后的页数。控件歧义或余量不足时，主路线仍存档，`audio_check_skipped` 给出原因，音频门槛继续要求实测。独立 Web 基准从协议 5 起在双端 A 路线使用相同的自动识别。
2. 主路线照常走到结局并保存。音频检查在同一不可变工程快照、同设备和种子的新页面重放核心动作之前的前缀。随后在**同一页面**完成“点静音 → 核心动作 → 可选回位 → 点恢复 → 同一核心动作”。复用 `perform`、真实 CDP 输入和 `__rjProductionProbe`。两次核心动作均须有正向状态变化或已确认的玩法事件。例如拾取一次就算一次有效输入，点击已空的格子应提示换动作或补回位。回位走正常玩家输入并维持静音状态。前缀和回位计入场景的步骤与时长上限，在启动浏览器前给出超限的步骤和需要缩短的时长。
3. 两次输入的键、组合键、鼠标键、选择器及索引、触点起止坐标和按住时长从原步骤复制。只在主路线采集该动作的连拍。现有 `_audio_route_issue` 继续核对静音时两路均低于 `0.001`、恢复后音乐与事件音均达到 `0.001`。若动作未生效，提示修路线。若动作成立而恢复后只有音乐，返回 `restored_core / sfx` 与实测峰值。
4. 主报告的 `steps`、截图序号、`choice-result` 使用主路线索引。将完整音频步骤放入同一份带哈希的 `report.json` 中，例如 `audio_trial.steps`，另记源步骤、设备、用时与错误。`production_results` 只使用同一当前版本合格报告里的一条完整音频链。附加回放计入试玩用时与资源额度。`scenario_key` 忽略缺失或为 null 的新字段，有配置时纳入身份。独立评测的 `quality-routes.json` 读取器同时支持既有 A/B 步骤数组和含 `steps/audio_check` 的分支对象，才能从工程包重建相同证据。[场景与浏览器输入](../core/ruojing/playtesting.py) · [工具与证据归档](../core/ruojing/tools/playtest.py) · [独立评测](../core/ruojing/web_quality_benchmark.py)

**冰湖实机对照。** 在 Edge 158.0.4370.61 中，各用一次桌面按键和手机触控模拟运行原模板。先静音并成功右滑，恢复声音后在岸边再按右，向左回位后再按右。表中数值是生产探针记录的每步 RMS 峰值，顺序为音乐 / 事件音。两端在撞岸时都得到 `unexpected_level`、影响项 `sfx`，回位后重做有效滑行，两端音频门槛均通过。这组对照使用现有手写步骤，验证拟议自动复测应当辨别的两种情况。[探针算法](../core/ruojing/game_probe.js)

| 真实操作 | 位置 | 桌面按键 | 手机触控模拟 |
| --- | --- | --- | --- |
| 静音中右滑 | 10 → 12 | 0 / 0 | 0 / 0 |
| 恢复后在冰岸按右 | 12 → 12 | 0.041468 / 0 | 0.040308 / 0 |
| 回位后再次右滑 | 10 → 12 | 0.041834 / 0.053856 | 0.041087 / 0.088639 |

性能采样沿用当前的 rAF 间隔和 Long Tasks。已有路线达到每端 60 个有效间隔时直接使用。短路线若需补采样，在独立重放的可玩峰值段收集至 60 个间隔或到达回放预算。在回执里给出设备、实际间隔数和最长任务。原主路线已有的 ≥200 ms 长任务继续触发失败。这样无需 Agent 特意在主路线中插入“一秒等待”，低帧率和长任务也有可核对的原始值。[性能采样器](../core/ruojing/playtest_diagnostics.py)

## 3. 把手感、声音和界面接到玩法事件上

建议把以下文件放在 `core/ruojing/engines/vendor/`，均可由浏览器直接加载。接口围绕游戏已经判定的事件设计。例如“滑到冰岸”触发减速反馈，“拾到包裹”才触发计分声。制作者仍决定这两个事件发生的规则。

| 拟新增模块 | 制作者调用 | 首版实现与验收 |
| --- | --- | --- |
| `ruojing-juice.js` | `createJuice()` 返回 `hitstop/consumeDt`、`shake/cameraOffset`、`spring`、`createActionBuffer`、`burst/popup/flash`、`update/render/reset` | 顿帧按真实时间结束，期间继续收集输入。冲击强度随时间衰减，其平方决定镜头渲染偏移。粒子池和飘字池默认上限 240 和 32，提供火花、尘土、冲击环、残影和彩纸。减少动态效果的偏好关闭震屏与白闪。测低帧率下弹簧稳定、跳跃预输入只消费一次、重开清空。 |
| `ruojing-synth.js` | `createSynthAudio({mood, tempo, masterGain})` 返回 `startMusic/stopMusic/setIntensity`、`play(preset, options)`、`effect(frequency, url)`、`mute/muted` 和 `dispose` | 第一次真实手势解锁 AudioContext。音乐、事件音各经过可静音增益和独立 Analyser，再汇入压缩器和输出。采样点在静音后。用音频时钟排低音、和弦及旋律，提供明快、紧张、舒缓、悬疑四种情绪。跳跃、落地、命中、拾取等音效用短包络、音高微扰和可选噪声。URL 音频也走相应总线。测停止后迟到的解码结果、反复开始、销毁和两条总线的静音。 |
| `ruojing-ui.js`、`ruojing-ui.css` | `createGameUI({title, theme, hud, controls, actions, onStart, onRestart, onPause, onMuteToggle, onControlChange})` 返回 `setPhase/setHud/showResult/dismissHint/setMuted/getInput/destroy` | 使用游戏配色变量、可聚焦按钮、开场/暂停/结算面板、首次有效输入后淡出的提示。方向键、左右键、摇杆及动作键按需启用。HUD 重要值可换行，触区至少 48×48 CSS 像素，处理 safe-area、双指、pointercancel 与失焦。测 390×844 长文本和峰值计数、两指移动加动作、松手清零、结算后焦点。局内信息和触控节点分别带 `data-rj-hud`、`data-rj-touch`，静音按钮带 `id="mute"`、`data-rj-mute` 和 `aria-pressed`。 |
| `ruojing-bootstrap.js` | `await bootstrapGame({inspect, selfTests, onTuning, onSuspend, audioOptions, init})` | 复用现有 `loadTuning`，把参数和音频实例传给 `init`。在素材就绪、首屏挂载、输入绑定完成后设置 `__ruojingReady=true`。必需调参损坏时保留具体加载错误。后台和失焦触发幂等暂停，销毁时释放自己安装的监听。旧 `createGameAudio({notes})` 与采用它的模板继续从原入口运行。 |

工程指南可给一个拾取事件的调用示例。这里的 `onParcelCollected` 由游戏在确实拾取后调用，主循环负责驱动 `juice.update(dt)` 与 `juice.render(ctx)`。

```js
function onParcelCollected({x, y, total}, {ui, juice, audio}) {
  ui.setHud({parcels: total});
  juice.burst(x, y, {preset: "spark", count: 8, color: "#ffd166"});
  void audio.play("coin");
}
```

**分发需覆盖三条路径。** 在 `engines/web.py` 定义一份生产库文件清单，供新建 2D/3D 脚手架、`runtime/team.py` 的完整成品任务和 `template_manifest.py` 的共享资源查找复用。新建时使用 `write_if_missing`，成品任务在模板安装和基线保存后按缺失文件批量补齐，已有自定义同名文件按项目版本处理。`pyproject.toml` 已收集顶层 `ruojing-*.js`，还需增加顶层 CSS。原生页面在 HTML 中用 `<link rel="stylesheet">` 引入本地 CSS。在打包测试里只提供 `standalone.html`，实际开始游戏、触发反馈并静音再恢复，检查 CSS、调参 JSON 和声音均来自成品。[脚手架](../core/ruojing/engines/web.py) · [成品启动](../core/ruojing/runtime/team.py) · [发行资源](../core/pyproject.toml) · [单文件打包](../core/ruojing/engines/web_bundle.py)

## 4. 缩短提示，把修复信息放在失败发生处

`production_prompt(policy)` 只输出本档要求。高档有声任务可用下面这段作为主体，入口再附已配置的能力及适用门槛。以同一配置从 1,905 字符降至 950 以内作为首版目标。schema 变长同样消耗上下文，因此同时看运行时记录的 `system_and_tools_tokens` 和供应商实际用量。[提示注入](../core/ruojing/runtime/prompts.py) · [预算诊断](../core/ruojing/runtime/agent.py)

> 先做出玩家可用的一次核心选择。设计正文写入 PLAN.md（团队用 GDD.md）。用 save_production_contract 保存设计、调参、英文画风及素材清单。参数与断言使用 `run_speed` 这样的小写蛇形 ID（`^[a-z][a-z0-9_]{0,39}$`）。素材槽的 kind 只能是 image 或 model，P0 素材绑定实际使用它的 check_id。在线素材能力关闭时，记录你选用的本地资源。可从 vendor 下的 ruojing-bootstrap.js、ruojing-juice.js、ruojing-synth.js、ruojing-ui.js 取用表现模块。
>
> 在 desktop 和 mobile 各走一条正常玩家路线。核心输入标 core，附状态断言和一次连拍。峰值标 peak，高潮标 climax 并截图。需要恢复原局面才能重复的动作在 audio_check 中填写 rearm_steps。双端 review_playtest 后查看 check_production_quality，按失败项修复并在最终版本重放。

素材门槛失败时，在现有 `coverage` 旁增加逐槽诊断。每个失败槽返回期望路径、绑定 ID，以及同一合格局内帧上实测的设备、标签、通过的 `check_id`、`runtime.assets` 和截图引用。模型回执只列少量最相关帧，完整观测留在原报告。例如“右滑步骤 `stop_at_bank` 通过，画面实见 `assets/skater.svg`，清单期望 `assets/courier.svg`”，制作人即可检查路径。如果素材与断言各自出现在不同帧，应要求在同一次动作取证。[素材与动作匹配](../core/ruojing/game_production.py)

## 合并顺序与验收

| 可独立交付的改动 | 合并前应取得的证据 |
| --- | --- |
| ① 契约工具和逐槽诊断 | 走真实工具注册入口测试四项一起提交、分批提交、精确对齐/真正越界、缺图/空文件、静音及降级说明、旧标签。任一文件冲突或写盘中途失败，核对四份内容和版本回执。用同路径不同帧做诊断反例。 |
| ② 音频检查和性能补采样 | Edge 桌面 1440×900、手机触控模拟 390×844 各跑拾取和冰湖。主路线的选择、计步、结局、重开与原版一致。注入静音无效、只静音乐、恢复后无事件音及撞岸空操作，逐项核对设备和原因。手写路线、旧场景身份、录制、短路线上真实帧数有独立回归。 |
| ③ 标准库和分发 | 新建 2D/3D、从模板改作、自定义同名模块、从 wheel 安装、单 HTML 隔离试玩各验一次。用已冻结模板清单校验原始文件。主题变量在两端生效，关闭动态效果后仍能辨识动作结果，重开后不会重复响应一次输入。 |
| ④ 提示、工具指南及试点 | 更新 `engines/guides/web.md`、`tool-guides.json` 和受影响的工具 schema、提示及公开 API 快照。先比相同模型、预算、题目和素材的新旧若境，记录首次契约成功率、格式或路线返工工具调用数、双端完整交付率、耗时与实际 Token。中断算入分母。 |

Windows 下从 `core\` 运行现存四组核心回归。命令为每次运行分配独立短路径，适合并行的工作区。

```powershell
$rjBase = 'E:\rjp0-' + [guid]::NewGuid().ToString('N').Substring(0,6)
& '..\.venv\Scripts\python.exe' -B -m pytest -q tests/test_game_production.py tests/test_playtesting.py tests/test_web_quality.py tests/test_web_bundle.py --basetemp=$rjBase -p no:cacheprovider
```

**2026-12-11 改造前的回归基线。** 四组共 131 项，在本机 Edge 上一次连跑 130 项通过。唯一失败的用例是 `high-original-completed`。手机报告的玩法断言全部通过，采得 277 个帧间隔，最长主线程任务 **697 ms**，超过现行 200 ms 门槛。在新的短目录单独重跑该用例通过。[用例](../core/tests/test_game_production.py)

成品质量用同款游戏的双端试玩和隐藏来源的玩家偏好复核。可用“格式返工减少、原有通过路线守住、故障样品仍被拦下”决定是否推广 P0。与 Codex、Claude Code、Gemini CLI 的胜率要另取同题、等预算的独立作品，由共同评测器和玩家裁决。仓库已有十题及盲评设计可复用。[内部题集](../core/benchmarks/web-quality-v1.json) · [跨产品评测方法](agent-game-quality-research.md)

## 实测补记：主创看见了哪些画面（2026-12-12）

后续：[整局通关、乱序和挂机的 36 次实机回放，以及四组同题盲评操作步骤](web-game-quality-p1.md)。

在[双端回放实验](agent-game-quality-field-study.md#五复现与边界)的 30 对路线中，桌面与手机触控模拟各有 30 份报告。36 份以胜利结束、16 份以失败结束、8 份停在局中。用**同一批截图**离线比较两种选帧方式；“取前四张”是对照策略，不代表旧版本曾向主模型传过图。

| 选帧方式 | 总格数 | 含开场 | 同时含末帧及前一帧 | 其中以失败结束的路线 |
| --- | ---: | ---: | ---: | ---: |
| 顺序取前四张 | 238 | 60/60 | 20/60 | 6/16 |
| [按玩法阶段选帧](../core/ruojing/runtime/playtest_images.py) | 238 | 60/60 | 60/60 | 16/16 |

复核方法：取回放输出目录下的 `*/*/report.json`，分别用 `report["screenshots"][:4]` 与 `[panel[3] for panel in playtest_panels(report)]` 选图，按原记录检查首张、最后两张是否入选。失败子集按末帧 `state.phase == "lost"` 统计，不是断言报错数。样本均为 3–7 张静帧，无连拍、无结局后重开。连拍、重开与失败断言另有[合成用例](../core/tests/test_native_images.py)。这个结果只说明关键画面覆盖率，不能推断成本、交付率或玩家偏好。

冰湖实机测试使用 Edge 和固定回复模型。桌面 A/B 与一次音频复测共用三页；首个模型请求同时收到两张路线拼图和“主路线步骤 1，`position` 仍为 12”的提示。右滑已抵岸，先在 `audio_check.rearm_steps` 左滑回位再复测即可确认恢复后的有效输入，无需改动音效。拼图复用已有截图，不替代独立视觉评审；[主专家直接看图](visual-review.md#主专家直接看图)默认关闭。

单 Agent 的成品检查点按版本核验原报告和截图，模板回归只计入当前版本的结果。相同源码先通过桌面、再补齐手机时，[刷新指标和证据但只保存一份快照](../core/tests/test_rsi_evolution.py)。下一步应在同题、同模型、等预算下切换看图开关，统计实际用量、一次修正率和双端交付，再对合格成品做隐藏来源的玩家盲评。
