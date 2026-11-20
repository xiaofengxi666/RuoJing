# DSL 导出、诊断与 UE 资产

DSL 的四个导出目标、Agent 工具参数、界面选项和验证状态共用
`core/ruojing/engines/build-capabilities.json`。引擎 API 的 `export_targets` 和
`rjc capabilities` 提供相同清单。[构建能力参考](build-capabilities.md)由它生成；修改后运行
`python core/scripts/generate_build_capabilities.py`，使用 `--check` 检查文档是否过期。

构建结果新增结构化 `diagnostics`：保留 RJD 编码、严重程度、原始源码行列、消息和修复提示。
成功编译的警告经过静态检查、浏览器冒烟和导出仍然保留，工程页与画布构建结果可查看；Agent
得到同样的数据及摘要。`ok=true` 表示所请求步骤通过，警告和验证范围仍需分别阅读。

## 在原项目交付网页游戏

1. 选择「打开已有项目」，引擎选 DSL，选择直接含 `.rj` 或 `.rj.ts` 源文件的目录。不用复制项目，也不用在作者目录创建 `index.html`。
2. 在项目页点击「生成网页版本」。成功后可试玩 `export/web/index.html`；生成成功不等于玩法通过验收。「验证当前版本」只检查本次生成的网页，不重新编译。选择实际要核对的设备和玩法，例如首枚金币的分值、胜利条件、重开后的分数与金币。
3. 点击「发布作品」下载公开完整版，或从项目列表把它收录进作品画廊。两种包只含清单中的网页、运行库和可公开游戏资源，不带作者根目录、源映射、运行记录或其它引擎工程。发布前仍须核对 `assets/` 中的内容可以公开。解压后用静态 HTTP 服务提供 `site/`；玩家不需要启动 Core。下载不是上线。

构建记录丢失或损坏时，或源码、模型来源、网页产物发生变化时，旧版本不能继续验收或导出。重新生成后再验收；手动改过编译器管理的文件时，应先按 `RJD4002` 提示保留并处理改动，编译不会强行覆盖。仅生成 Godot、Cocos 或 UE 的工程不影响现有 Web 验收，也不表示这些引擎已通过。尚未验收的新构建仍可导出，`release.json` 如实记录 `delivery.target=web`、验收状态及范围。DSL 不提供独立试玩版或付费商店。

## 按属性含义编辑数值

调整 `.rj` 中已有实体或预制体属性、全局状态初值的数值字面量时，用 `dsl_edit_property` 的 `edits` 列出目标（属性写 `Player.speed`，状态只写名字如 `lives`）、预期旧值和新值，可一次提交多项，属性和状态可以混合。`dsl_outline` 会标出这些数值的当前值（`prop speed = 6`、`state lives: int = 3`），不必为取旧值读全文；标 `[文本编辑]` 的是表达式或非数值。各项基于同一份源码核对旧值和唯一性，合并后编译整份候选工程，全部通过且 `apply=true` 才原子写入，否则一项都不写；不带 `apply` 只返回差异。`source_revision` 可选：不传时以工具读到的源码版本为准，写入前复核，期间源码被改即拒绝；传了还要求整份源码与 `dsl_outline` 时一致——旧值相符只说明目标属性没变。此工具不编辑 `.rj.ts`、表达式或生成物，其他修改仍用常规文件工具；它也不保证模型点对了目标。

在 `gpt-6.2-astra` 的固定工具试验中，双方均成功且用量完整的 17 对，语义编辑平均少用 27.6% Token。写入后验收即停的 18 对，每次成功少用 38.2%。用例覆盖小文件、230 行工程和一次修改多个属性。[固定工具对照记录](evidence/dsl-property-edit-pilot-20261119.md)

同一模型使用完整生产角色时，跳跃、初始生命、手感调整三题的首次写入都选了语义工具。这三题双方均交付，提供语义工具时平均 148,015 Token，移除后平均 145,873 Token。默认模型 `qwen-plus` 和实际账单需另行验证。[生产角色逐题结果](evidence/agent-live-20261120.md#dsl-生产角色)

复测：在 `core/` 运行 `python -m pytest tests/test_dsl_web_delivery.py -p no:cacheprovider --basetemp=<新的短临时目录>`。真实浏览器用例需要 Node、DSL 编译器及 Edge/Chrome；它不使用付费模型，会在关闭 Core 后用桌面键盘和手机尺寸的触屏模拟再次游玩解压出的作品。操作和验证边界见[网页交付验收记录](evidence/dsl-web-publication-20261119.md)。

数值编辑生产基准中，`ruby-worth` 检查指定基础属性和其余源码的差异。`ruby-pickup-score` 用相同的跳跃拾取、重开和拾取金币操作重放修改前后的生成游戏，记录每次拾取时的分数差值。原始基线为红宝石 4 分、金币 1 分，玩法目标为红宝石 8 分、金币 1 分。逐帧记录保存在对应试次的 `pickup-before.json` 和 `pickup-after.json`。

## UE 导出

编译器检查模型、音频和显式贴图引用是否存在于作者工程 `assets/` 下，同时检查 GLB/glTF 的外部
buffer、image 依赖。缺失文件、远端依赖、越出资产目录的引用返回 RJD4005，保留之前的导出。
原始资产复制到 `Content/Imported/`，导出工程还包含：

| 文件 | 用途 |
| --- | --- |
| `Tools/asset-manifest.json` | 原始文件相对路径、大小、SHA-256、预期 UE 资源路径与命名动作 |
| `Tools/import_assets.py` | 在 UE Python 环境校验全部文件，然后导入并检查资源引用 |
| `Content/RuoJing/Materials/` | 由 DSL 声明生成的 UE 材质资产；执行脚本后才存在 |
| `Saved/RuoJing/asset-import.json` | 实际导入结果、资源引用、错误及本次请求标识；执行导入后才存在 |
| `README.md` | 解压后的打开、插件启用、导入及独立接手说明 |

新工程启用 Python Editor Script Plugin 和 Editor Scripting Utilities。已有 `.uproject` 是种子文件，
编译器保留编辑器对它的修改；旧工程需在 UE 插件设置中启用这两个插件。

本机安装 UE 时，导出先构建 C++ 工程，再执行随包脚本；导入失败不生成新的 ZIP。成功后 ZIP 包含
生成的 `.uasset` 和报告。重复导入来源及依赖指纹相同的资源可复用已有资源；导入器拒绝覆盖无来源记录或来源、依赖已改变
的目标，保留现有资产，请使用新的导出目录继续。材质参数调整会生成新的版本路径，改回旧参数时通过导入历史复用旧版本。
ZIP 只包含当前使用的材质版本，本地历史文件继续保留。报告必须与本次请求、清单指纹和预期资源及材质逐项匹配，
旧报告或单独的进程退出码不能作为通过证据。

没有 UE 时，ZIP 包含原始资产、依赖清单和脚本，显示「已生成，未验证」及「资产待导入」。解压后
按 README 在 UE 内执行脚本。结构化 `details.asset_import` 单独记录待导入数量、是否执行、是否通过，
与 `details.verification` 的构建范围分别展示。

导入器支持工厂能生成唯一主资源的模型、音频和贴图；模型动作还需 glTF 导入器正确生成命名剪辑和
匹配骨架，缺失或歧义会报错。脚本兼容 UE5.8 将模型名与动作名直接拼接的命名方式，并创建与运行时一致的引用。

基本体材质支持 `texture × color`、`metallic`、`roughness`、`emission`、`emissiveColor` 和 `opacity`。
透明度小于 1 时生成半透明材质；贴图 alpha 乘以材质透明度。生成器检查节点连接、材质编译结果、参数及贴图绑定，
失败时不交付新的 ZIP。模型继续使用 glTF 自带材质。三位颜色值（例如 `#fff`）与六位写法按相同规则解析。
移除了原先提示贴图按纯色渲染的 RJD4004；模型导入等其余警告仍然保留。

### 可选 DreamShader

普通 UE 导出不需要 DreamShader。在导出工程的 `.uproject` 中启用插件，或把默认启用的插件装到该工程的 `Plugins/DreamShader/`，再从若境导出，就会同时交付每个 DSL 材质对应的 `DShader/RuoJing/DreamShader/M_*.dss`。`.uproject` 显式禁用优先于目录探测。命令行也可指定 `rjc build <工程> --target unreal --ue-materials dreamshader`（或 `native` 只生成原生材质）。新建的可选工程使用 `Optional: true`；已有 `.uproject` 不改写，若手动声明了必需插件，接收端仍须满足该声明。

先用 `Tools/import_assets.py` 导入贴图和原生材质。要使用 `.dss`，在启用了插件的 UE 中分别执行 `-run=DreamShader check -Source=<文件>` 和 `-run=DreamShader compile -Source=<文件>`。游戏优先使用 `/Game/RuoJing/DreamShader/` 中已载入或已保存的材质，找不到时使用 `/Game/RuoJing/Materials/` 的原生材质。两套材质都通过动态材质实例着色，不覆盖彼此。

ZIP 只带本次编译生成的 `.dss`，不分发插件、手写着色器或历史插件资产。普通导出不会替用户运行插件命令；`details.dreamshader.verification=generated_unverified` 只描述 `.dss`，不改变整份工程的构建状态。修改生成的 `.dss` 后重建或切回 `native` 均受 RJD4002 保护。

## 验证

在 `core/` 运行 `scripts/verify_dsl_delivery.py --output <新的输出目录> --without-unreal`，
校验未安装引擎时的完整交付。换为 `--unreal-path <UnrealEditor-Cmd.exe>` 可执行真实构建和导入。
脚本使用自己的模型、贴图和 WAV，不调用模型服务。

先完成未安装引擎的验收，再从仓库根目录运行 `node core/scripts/verify_dsl_delivery_ui.mjs`，检查
真实 Edge 中的目标选择、警告、资产状态、ZIP 下载、390px 布局和缺失资产失败路径。
`RUOJING_DSL_DELIVERY_FIXTURE` 指向上一步输出下的 `game/`，`RUOJING_DSL_DELIVERY_UI_OUTPUT` 可指定
界面证据目录；默认分别使用 `.validation/dsl-delivery-p0-portable/game` 和 `.validation/dsl-delivery-p0-ui`。

共享能力和诊断贯通的结果见 [首轮验证记录](evidence/dsl-delivery-20261117.md)；材质与骨骼动画的实际结果、
GPU 截图和验证边界见 [UE 材质与动画验证记录](evidence/dsl-unreal-materials-20261117.md)。

`scripts/verify_dsl_unreal_assets.py --output <新的输出目录> --editor <UnrealEditor-Cmd.exe>` 额外使用带
`idle`、`walk` 的骨骼 glTF，检查实际动画时间与骨骼姿态、贴图参数和 GPU 视口截图。
`--reuse-fixture` 保留已有合成工程，刷新用于观察的 native 扩展，并备份上次报告后重新检查。
复跑允许已验证材质返回 `unchanged`；每次运行都需重新生成运动报告和截图，ZIP 中仅有当前材质版本。
图像样例固定曝光与泛光，仅验证该样例的四色纹理，不代替完整游戏的画面或手感验收。

加 `--dreamshader` 验证已安装的插件：要求 `.dss` 在 ZIP 中、插件检查无诊断、本次保存的 `.uasset` 路径与指纹正确，并要求实际 GPU 运行绑定该材质而非回退。`--reuse-fixture <此前的合成游戏目录>` 可复用已经编译过插件的隔离工程，并用新的 `--output` 单独保存证据。脚本不安装插件。
