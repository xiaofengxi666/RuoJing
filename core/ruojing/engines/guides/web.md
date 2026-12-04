# 网页小游戏规范（{dimension}）

目标：在桌面和手机浏览器中通过 HTTP 预览 `index.html` 即可游玩，无需构建步骤，单个文件夹可部署到任意静态服务器。ES Module 不保证支持双击 file:// 打开。

## 制作质量与设计

规则型游戏可在独立 ES 模块 `src/rules.js` 定义并导出 `createState(seed, config)` 和 `step(state, action)`，由正常输入与更新循环共用。config 来自可选的 `src/rules.json`，缺省为 null。模块只依赖种子、逻辑 tick 和 JSON 数据，不导入其他模块。工程师和 QA 可用 `check_game_rules` 重放路线，传入 seed 和 routes，每条含 name、actions、expect，逐动作重复次数可填 repetitions。工具在 QuickJS 中记录初态与每步状态的 SHA-256；固定清单的 simulate 项用顶层 criterion_id 绑定。旧项目也可通过浏览器的 `window.__ruojingRules` 重放。

已有 Web RJ-Env 适配的项目可传 `environment="rj-env"`，由 `src/rules.js` 的 `createEnvironment(config)` 返回 v1 实例。`reset(seed)`、`step({action}, dt)` 与 `observe()` 同步返回 JSON 观测。`step_seconds` 定义每步秒数，`expect` 从完整观测按路径读取 `states`、`events`、`score` 和 `result` 等字段。浏览器可用同一工厂提供独立的 `window.__rj`，实际玩法仍由真实输入和 `window.__ruojingInspect()` 验收。

游戏可选提供同步 `window.__ruojingSelfTests()`，返回例如 `[{name:"库存非负", passed:stock >= 0}]`。每条可带 detail，名称唯一，返回 1–32 条、总共最多 8 KiB。试玩在操作结束时调用，逐条记录结果，同一次同步调用前后的 `__ruojingInspect()` 快照必须一致。

- 纯展示页面以 presentation 验收清单为准：检查加载状态、旋转/缩放/光照、桌面与手机布局，不强加游戏循环、分数、胜负、重开或音效。快速直出不强制新增设计文档，工程师负责设计与实现。
- 按本次任务保存的制作质量完成可玩的指定流程。标准档交付玩法闭环和基础反馈，高档打磨手感与表现，极高档精修主场景和关键资产，最高档按代表场景验收画面和性能。Ultra 档沿指定路线精修关键场景和转场，按快照中的成品参考补齐开场与加载、各级菜单、HUD 和声音分层，并用目标设备实测发行构建的帧时间和加载。
- 开工先读用户需求、现有代码、GDD 与资产；已有脚手架只是技术演示，必须实现用户指定的玩法，不能只修改名称后交付。
- 先确定 3–5 个主题色、字体层级、角色轮廓、场景层次和 HUD 位置。完整游戏在规划时先查项目与内置素材库，优先用与题材匹配且许可明确的素材。有已启用的生成服务时按独立槽位并行准备主体、场景和声音，将局内使用位置写进素材清单。缺少合适的现成素材及生成服务时，制作符合风格的原创或程序化素材和循环伴奏，并记录实际采用的方式。
- 以运行快照的机器验收为准。把核心取舍、高潮及失败条件记录在设计契约中，使用局内步骤的 `purpose`、断言和连拍保留证据。游戏从 `tuning.json` 读取可实时修改的数值；游戏逻辑直接使用这些参数。
- 高档要有清晰的新手引导、有节奏的挑战变化、及时可辨的操作/受击/得分反馈、结算与再来一局。游戏规模服从核心体验，不堆砌与需求无关的系统。
- 从脚手架新建游戏时，读完相关文件后，首个写入回合只完成一个小而可运行的模块：只发一次单文件写入或编辑，不在这一回合推演整站或同时生成 HTML、CSS 和 JS。确认写入成功，再按依赖分文件补齐并验证。
- 修复已有游戏时优先用 `edit_file` 做最小补丁，保留无关的界面、输入与玩法并验证回归。不要为了高品质目标重新拆分或重写整站。
- 收尾条件：同一工程版本在目标设备上的功能试玩和必需视觉项均已通过，`review_playtest` 无 blocker/major、只剩 minor/suggestion 时优先交付。可选样式微调最多合并一轮，随后复验并总结；剩余建议列为后续事项，不逐项「改 CSS → 双端试玩 → 再评审」，也不为此申请整轮续跑。功能回归失败、阻塞级缺陷和必需验收项未通过仍须修复。

## 结构
- `index.html`：入口，`<script type="module" src="src/main.js">`。
- `src/*.js`：原生 ES Module，按职责拆分（`game.js` 主循环、`input.js` 输入、`scenes/*.js` 关卡/界面、`audio.js` 音效）。相对导入必须带 `.js` 后缀。
- `assets/`：图片、模型、音频（通过 `import_asset` 复制进来，代码中使用相对路径 `./assets/xxx.png`）。
- 源码不依赖 npm 安装或构建脚本，不使用 TypeScript、JSX。用户要求单文件交付时，使用内置 `bundle_web_game` 合并模块和 CSS，默认输出 `standalone.html`，保留可维护源码；不逐段复制已有库。模块中的资源使用 `new URL('../assets/x.png', import.meta.url).href`，既可直接预览也可内嵌打包。随后调用 `play_game(entry="standalone.html", standalone=true, ...)`，仅提供产物 HTML 来检查是否遗漏外部文件依赖；打包成功不能代替玩法验收。

## 2D（Canvas 2D）
- 使用 `requestAnimationFrame` + 固定上限的 `dt`（`Math.min(dt, 0.05)`）。
- 按 `Math.min(devicePixelRatio || 1, 2)` 缩放画布；逻辑坐标使用 CSS 像素，输入坐标从画布 boundingClientRect 换算。限制像素比，避免手机高分屏产生不必要的 GPU 负担。
- 图片加载：`const img = new Image(); img.src = './assets/x.png'; await img.decode();`，全部加载完成后再开始游戏。
- 异步资源较多时，加载前设置 `window.__ruojingReady=false`，资源与首屏准备好后设为 `true`。截图工具等待字体、DOM 图片和这个可选标记；它不是游戏正确性的证明。视觉回归可固定随机种子，但仍需按同一操作流程和状态截图。
- `render_sprites` 生成的精灵图带同名 `.json` 帧信息（每个动作一行，`anchor` 是脚底在单帧内的像素坐标），按 (x, y) 为脚底位置绘制：
```js
const info = await (await fetch('./assets/hero_side.json')).json();
const sheet = new Image(); sheet.src = './assets/' + info.image; await sheet.decode();
const anims = Object.fromEntries(info.animations.map(a => [a.name, a]));
function drawSprite(ctx, name, t, x, y, facing = 1, scale = 1) {
  const a = anims[name];
  const step = Math.floor(t * a.fps);
  const i = a.loop ? step % a.frames : Math.min(a.frames - 1, step);
  const { frame_width: w, frame_height: h, anchor: [ax, ay] } = info;
  ctx.save(); ctx.translate(x, y); ctx.scale(facing * scale, scale);
  ctx.drawImage(sheet, i * w, a.row * h, w, h, -ax, -ay, w, h);
  ctx.restore();
}
```
  side 视角角色朝右，`facing = -1` 以脚底为轴翻转；`style` 为 `pixel` 时设 `ctx.imageSmoothingEnabled = false`。动作已原地播放，`advance_px / duration` 是动画对应的移动速度（像素/秒），角色速度按它设置可避免滑步。
- 碰撞用 AABB / 圆形检测即可；粒子、震屏、缓动能显著提升手感。

## 3D（three.js）
- **优先复用本地 three.js**：新建 3D 工程自带 `vendor/three/three.module.js`、`three.core.js`、`addons/loaders/GLTFLoader.js`、`addons/controls/OrbitControls.js`、`addons/utils/BufferGeometryUtils.js`、`addons/utils/SkeletonUtils.js`、`addons/environments/RoomEnvironment.js`，以及 `addons/postprocessing/` 与 `addons/shaders/` 下的后处理扩展。先检查现有 importmap 与文件，不重新造渲染器或解析器。仅确实缺库时导入本地资产或自建 WebGL2；试玩禁止外网和 CDN。本地版本是 r180（技能包正文按 r186 编写）：`THREE.Clock` 与 `THREE.Timer` 都可用，上面未列出的扩展（如 HDRLoader、DRACOLoader）未本地化。
- importmap 示例：
  ```json
  {
    "imports": {
      "three": "./vendor/three/three.module.js",
      "three/addons/": "./vendor/three/addons/"
    }
  }
  ```
- `renderer.setAnimationLoop(loop)`；监听 resize 更新相机与渲染尺寸。
- 从 `src/main.js` 加载模型：`const url = new URL('../assets/x.glb', import.meta.url).href; const gltf = await new GLTFLoader().loadAsync(url); scene.add(gltf.scene);`。单文件打包会内嵌 glTF/GLB 引用的本地缓冲和贴图；不要改成运行时拼接路径。
- 像素比封顶，避免高分屏超采样：`renderer.setPixelRatio(Math.min(devicePixelRatio || 1, 2))`；色调映射用 `renderer.toneMapping = THREE.ACESFilmicToneMapping`。
- 灯光与氛围决定底价：一盏主光定方向（夜景用冷色主光）加若干补光或点光，不要让全场只靠一个白色平行光；用 `scene.fog`（或 `FogExp2`）把远景压进背景色拉开纵深；阴影只给主要投射者开启，`castShadow` 不开全场。
- 极高及以上档的开阔场景：成片植被用 `InstancedMesh`，风在顶点着色器里按世界坐标和时间摆动（`onBeforeCompile` 注入 uniform），不逐帧改实例矩阵。方向光与阴影相机跟随玩家，视锥只包住可玩范围并按阴影纹素对齐，移动时阴影不闪。骨骼角色用 `AnimationMixer`，切换动作时 `crossFadeTo` 过渡。
- 高档画面搭后处理链：`RenderPass` → `UnrealBloomPass`（泛光）→ `OutputPass`（色调映射与色彩空间输出）→ `FXAAPass`（抗锯齿）；颗粒与暗角用 `FilmPass`、`VignetteShader` 经 `ShaderPass` 轻量叠加，强度以几乎不可察觉为准。
- 泛光很强，自发光与高亮材质的颜色分量峰值控制在 2–3 倍；画面过曝成一片白时，先降材质亮度与 `bloomPass.strength`，再调 `renderer.toneMappingExposure`，不要一上来加更多光。

## 通用要求
- 同时支持键盘与触屏/鼠标（Pointer Events），触控区域建议至少 44 CSS 像素。处理 pointercancel、丢失捕获和 keyup，blur / visibilitychange 时清空输入并自动暂停，恢复需显式操作且重置帧时间。防止方向键滚动，仅对游戏操作键 preventDefault。
- resize 后重设画布变换、保持角色和交互区域在边界内；考虑 safe-area-inset 与 100dvh，窄屏 HUD 不遮住玩法。对角移动归一化，碰撞与速度独立于帧率。
- 有完整循环：标题/开始 → 游玩 → 失败或胜利 → 重新开始；显示分数等 HUD（可用绝对定位的 DOM 元素）。
- 音频需在首次用户交互后再 `AudioContext.resume()`；可以用 WebAudio 合成简单音效，无需音频文件。
- 最高分可存 `localStorage`，读写须 try/catch，校验数值；浏览器限制存储时游戏仍能运行。音效有开关，音频启动失败时静音继续。
- 只保留一个游戏循环。重开时重置输入、分数、实体、计时器和难度，不重复绑定监听或启动额外循环。实体和粒子设数量上限；尊重 prefers-reduced-motion，降低震屏/闪烁。
- 不要访问外部网络（必须本地化 three.js 或用原生 WebGL2）。

## 自检流程
写完调用 `engine_validate`（引用文件检查 + 脚本语法检查），再调用 `engine_run`（无头浏览器加载并收集运行时错误）与 `read_runtime_errors`，有错误就修复后重试。

长文件分段生成的续写标记使用独占一行的 `/* PART-1 */`（后续数字递增），HTML 注释使用 `<!-- PART-1 -->`。完成前补齐实现并移除标记；`engine_validate` 与 Web 发布包 `engine_export` 会检查自有 HTML、JS、CSS 源文件中的约定标记，返回文件与行号。字符串示例、普通 TODO 和日志不属于未完成标记。

验收清单覆盖：开始 → 输入 → 得分/目标 → 胜负 → 连续重开两次、暂停恢复、键盘与触屏、390×844 和 1440×900 的布局、资源加载失败。无头加载只证明启动，不证明交互已测试；报告分别列出实际检查、代码审阅与尚待人工试玩的项目，不能编造帧率或测试成绩。

## 实际试玩与只读观测

### GLB 交付规格与运行引用

有明确模型规格时，在工程根目录建立 `MODEL_DELIVERY.json`：

```json
{"schema":1,"models":[{"target":"assets/models/prop.glb","unit":"meter","up_axis":"+Y","dimensions_m":[2,1,3],"tolerance_m":0.02,"ground_origin":true,"required_materials":["wood"],"max_triangles":2000,"require_runtime":true}]}
```

尺寸示例仅说明 X/Y/Z 字段（Y 是高度），实际数值按需求填写，不按示例改造模型。可选字段有 `max_materials`、`collision_nodes`（命名网格代理）、`animations`（命名剪辑）、`forward_axis`（+X/-X/+Z/-Z）与 `forward_marker`（从导出原点指向正面的命名节点）。没有正面标记时朝向不可自动确认。未知字段和重复路径会报错。不得为消除失败而降低交付标准。

先 `import_asset` 导入模型，再在 `src/main.js` 中使用 `import { loadModel } from '../vendor/ruojing-models.js'` 和 `const gltf = await loadModel(new URL('../assets/models/prop.glb', import.meta.url).href, scene)`。该模块已将 `gltf.scene` 加入传入的 three.js Scene，并记录真实加载字节和网格绘制；新建 3D 工程已自带，旧工程用 `install_model_delivery_runtime` 安装，替换前先读已有文件。永久销毁实例时调用 `gltf.releaseDeliveryObservation()` 释放观测记录；资源本身仍由游戏释放。

源码定稿后 `check_model_delivery` 测量实际 GLB，再 `play_game` 正常操作到使用模型的场景。模型的加载、场景树关联和默认渲染目标绘制至少需一次采样成立。缺少观测、字节不符或只加载未绘制都不能通过；不编造 `__ruojingModelEvidence` 数据。几何测量、运行报告绑定当前工程版本，清单/代码/模型/来源变化后重验。工程导出与最终 QA 会核对它们，但碰撞代理存在不代表物理碰撞有效，动画剪辑存在不代表已播放，绘制回调不代表像素可见或外观合格。

### 游戏状态观测

工程师在正常游戏入口暴露 `window.__ruojingInspect = () => ({ ... })`，同步返回真实当前状态的 JSON 快照，建议包含：

```js
window.__ruojingInspect = () => ({
  phase: game.phase, // menu / playing / paused / won / lost，GDD 说明实际枚举
  score: game.score,
  progress: game.progress,
  player: { x: game.player.x, y: game.player.y },
  level: game.level,
});
```

接口只读取已有数据，不修改状态、不推进时间、不触发开始/结束、不添加测试专用胜利路径，不返回凭据或不相关资料。字段按玩法选择，省略不存在的字段，不为满足样例造数据；快照不超过 8000 字符。DOM 游戏也可使用实际可见文字断言。需要正常操作才能进入玩法和结算，体验官通过浏览器键盘/鼠标/触屏触发。

含 state 断言的场景在页面准备完成后、执行步骤前检查该接口是否可调用，缺失时直接失败。异步初始化时先设置 `window.__ruojingReady=false`，待接口及资源就绪后设为 `true`；纯文字断言不强制要求状态接口。

`play_game` 每次从全新浏览器与空存储开始：desktop 1440×900，关闭触摸模拟；mobile 390×844，开启单点触摸模拟。支持 inspect、click（唯一可交互 selector 目标或 CSS 像素坐标）、key（键名如 ArrowRight、Space、ShiftLeft、KeyA 至 KeyZ、Digit0 至 Digit9）、touch（可拖动）、wait。key/click/wait 可用 `hold` 同时按住最多 3 个键（如 `{action:"key",key:"Space",hold:["KeyD"]}` 边移动边闪避）；click 可设 `button:"right"`，按住 duration_ms 后松开，用到右键的游戏须对 contextmenu 调用 preventDefault。每步可设置 expect：`{area:"controls",source:"state",path:"player.x",operator:"changed"}`，比较本步操作前后；或比较 phase、score 等真实状态。单次最多 40 步、60 秒操作时间，自动保存截图、断言和错误。试玩环境禁止外部网络、弹窗、下载、第三方页面与工作线程，只提供游戏文件。

观测中的 `device` 报告 maxTouchPoints、pointerCoarse 与 hover。`controls` 除矩形外报告 visible、effective_opacity（祖先透明度乘积）、pointer_events、enabled、in_viewport、hit_test（中心点实际命中元素）及 interactable。用 selector 点击或触摸时，隐藏、禁用、中心点在视口外或命中其他元素会明确失败；坐标输入按实际浏览器命中派发，须用真实状态断言确认响应。不能只凭按钮宽高或计时器变化判定手机移动正常。

选择器同时匹配工具栏和结算弹窗的同名按钮时，仅在恰好一个目标可交互时定位；多个可交互目标须用 id 等限定，或显式指定从 0 开始的 `selector_index`（仅按当前可交互目标排序，优先用 id）。禁止移动的负向测试可用 `operator:"unchanged"`；目标本来就会禁用或被结算层挡住时，才显式添加 `allow_blocked:true`（仅 click/touch + selector + state/unchanged）。记录会保留 blocked_inputs，不派发不可交互目标的输入，不计作成功操作，也不能补足正向玩法覆盖。不存在、索引越界或仍歧义的目标不会放行。断言失败先核对需求、实际路径与预期步数，不能为错误预期改坏正确玩法。

手机方向键、摇杆等控件应在初始化与玩法状态切换时同步显示并接收输入；如使用 `.visible` 类，须落实启用和恢复逻辑。按住移动须处理 pointerdown/up/cancel、失焦和 touch-action，松开后清除方向状态。分别实际试玩桌面与手机，手机按住方向键后检查玩家位置变化；发现透明度为 0、pointer-events 为 none 或命中画布时，先修正显示与遮挡，再核查事件监听。

新建完整游戏默认在桌面/手机分别取得开始、控制、目标进展、结算与重开的实际操作和成功断言。有固定验收清单时，按其 scope、web_coverage 选择适用设备与流程，不为沙盒或局部修改强加无关胜利条件。playtest 项的 expect 需包含对应 criterion_id，按 procedure 验证真实行为。失败后的下一次尝试仍从头开始，修复后系统自动重跑本轮历史场景。体验官使用截图视觉模型评价布局、反馈与可读性；音频、长时间手感和趣味性无法由静态画面确认，应明确保留真人体验事项。
