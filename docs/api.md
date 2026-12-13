# 若境 Core API 约定

Core 是一个本地 FastAPI 服务（默认 `http://127.0.0.1:8765`），前端（桌面壳 WebView2 / 浏览器）通过 REST + WebSocket 与其通信。所有 JSON 字段均为 snake_case，时间为 ISO-8601 字符串。

## 角色外部渲染

`POST /api/projects/{pid}/canvas/{nid}/character-workflow/render-sequence` 在活动版本已确认的 `animation` 阶段登记一份图集，返回标准工作流响应。使用 `version_id`、`expected_revision` 和稳定的 `request_id`；同编号、同内容重试不重复登记。先通过项目上传接口导入 PNG，然后在 `animations[].frames` 中按播放顺序传本项目图片资产 ID，不能传本机路径或外链。

```json
{"stage":"animation","version_id":"cv_example","expected_revision":18,"request_id":"render_01","renderer":"ue","view":"three_quarter","fps":12,"anchor":[0.5,1],"animations":[{"name":"idle","loop":true,"frames":["ast_first","ast_second"]}]}
```

`renderer` 可取 `ue/unity/blender/other`，是用户声明的来源；`view` 可取 `front/side/three_quarter/turntable`。统一帧率 1–60，锚点为单帧左上角起算的 0–1 比例。每份最多 9 个不重名动作，每动作 1–64 帧，合计至多 128 帧、128 MB，PNG 单帧上限 20 MB；图集最长边 8192、总像素不超过 16,777,216。每版本最多 8 份；失败不登记图集或更新版本。结果见 `version.render_sheets`，资产的 `meta.sheet.render_manifest` 记录模型和每帧的 SHA-256。已生成的旧交付包不覆盖；再次导出可获得含图集的新 ZIP。

## 本机鉴权

创作接口要求 `Authorization: Bearer <本次启动令牌或配对会话令牌>`。公开例外只有 `GET /api/health` 和 `POST /api/access/pair`，所有入口仍校验来源与 Host。缺失/无效凭据返回 401，不受信任来源或 Host 返回 403。桌面自动传递凭据；浏览器使用后端终端显示的配对码，刷新保留标签页会话，后端重启后重新配对。

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/access/pair` | `{code}` → `{token}`；配对码一次有效，成功后终端打印下一枚配对码 |
| POST | `/api/access/url` | 已鉴权请求 `{path}` → `{url, expires_in}`；路径仅限 `/files/`、指定下载入口、`/api/ws` 或 `/play/` |

文件票据绑定完整路径与查询参数，仅 GET/HEAD、有效期 300 秒；WebSocket 票据绑定项目、有效期 30 秒、仅使用一次。票据随 `__ticket` 查询参数提交，不能替代其他接口的主凭据。`/play/` 返回独立只读预览地址（3600 秒），不会在创作来源执行游戏。参见 [安全边界与部署说明](creator-security.md)。

## 社区作品发布

`POST /api/community/posts` 创建或更新项目的社区资料；`PATCH /api/community/posts/{post_id}` 局部更新标题、描述和标签。两者都需要创作凭据。发布静态试玩版本时，使用 `POST /api/community/posts/{post_id}/releases` 并提交当前 `expected_revision`、`scope`（`trial` 或 `full`）和 `public_content_confirmed: true`，可选传入当前版本封面。只接受现有发布校验支持的 Web 与 DSL 项目。每次发布都会把白名单文件复制为独立版本快照。

帖子响应包含 `latest_release`、`releases`、`share_url` 和可选的 `cover_url`。访客无需创作凭据即可打开 `GET /community/play/{post_id}/`；稳定链接跳转到最新版本，版本 URL 保持不变。撤回社区作品会删除所有版本文件，并让稳定链接与历史版本链接返回 404。发布版本不会替换项目文件。

默认分享地址使用当前服务的请求地址。若 Core 部署在 HTTPS 反向代理之后，可将 `RUOJING_COMMUNITY_PUBLIC_URL` 设为对外根域名。桌面版 Core 默认只监听本机回环地址，因此默认链接只能在运行若境的电脑上访问；配置公网域名不会自动开放本机端口或创建公网服务。

玩家接口统一以 `/community/play/{post_id}/player` 为前缀。需登录的请求使用本作品登录或注册响应中的 `token` 作为 Bearer 凭据。

| 方法 | 前缀之后的路径 | 说明 |
| --- | --- | --- |
| POST | `/register`、`/login` | 提交 `{name, password}`，返回 `{player, token}` |
| GET | `/me`、`/saves` | 分别查询当前玩家及其存档槽列表 |
| DELETE | `/session` | 注销当前会话 |
| GET、PUT | `/saves/{slot}` | 读取 `{data, revision}`，写入时提交 `{data, expected_revision}` |
| GET、POST | `/boards/{board}` | 公开读取前 50 名。登录后提交 `{score}`，返回个人最高分 |
| GET | `/room` | 查询自己的房间，无房间时返回 `null` |
| POST | `/rooms`、`/rooms/{code}/join` | 分别创建房间（可指定 `capacity`）或使用房间码加入 |
| PUT | `/rooms/{code}` | 成员以 `{data, expected_revision}` 更新共享状态，版本冲突返回 409 |
| DELETE | `/rooms/{code}/membership` | 离开房间 |

托管作品页持有玩家令牌，代游戏内的 SDK 调用这些接口。[玩家 SDK 用法与部署](creation-delivery.md#社区作品链接与玩家服务)

## 基础

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/health` | `{ok: true, version}` |
| GET | `/api/runtime/overview` | 需创作凭据；跨项目待处理运行、制作/排队数量、汇报待办与调度状态 |
| POST | `/api/runtime/run-index/rebuild` | 需创作凭据；从原始运行 JSON/JSONL 重建缓存 → `{indexed_runs}`，不执行运行、不修改回放 |
| GET | `/api/settings` | 当前设置；密钥字段返回 `"***"`（未设置为 `""`） |
| PUT | `/api/settings` | 局部更新设置（深合并）；服务地址未变时，密钥字段传 `"***"` 表示保持不变 |
| GET | `/api/settings/defaults` | 默认设置副本，API Key 为空，不修改当前配置 |
| GET | `/api/settings/export` | 当前设置副本，递归省略 API Key，可用作局部配置备份 |
| GET | `/api/settings/models` | 从已保存模型服务的 `/models` 获取 `{models: string[]}`；密钥仅用于后端请求，不返回前端 |
| POST | `/api/settings/model/test` | 用当前表单 `{base_url, api_key, model, protocol?, role?}` 测试流式连接，返回 `{ok, latency_ms, model}`。协议可选 `openai`（Chat Completions，默认）、`openai_responses`、`anthropic`、`google`。`anthropic` 的服务地址末段不是版本号（如 `/v1`）时，对话与模型列表请求会自动补上 `/v1`，保存的地址不变 |
| POST | `/api/settings/tts/preview` | 用已保存的语音配置合成 `{text, provider?}`，返回 MP3 或 WAV 音频，可直接试听 |
| GET | `/api/roles` | 专家列表 `Role[]` |
| GET | `/api/engines` | 引擎列表 `Engine[]` |
| GET | `/api/engines/paths` | 返回 Godot、Blender、Cocos Creator、Unity、Unreal、浏览器与 Node.js 的实际可执行文件绝对路径；键对应 `settings.engines` 的 `*_path`，未检测到为 `null`，不修改配置 |
| GET | `/api/engines/toolchains` | 返回微信与 Android 的组件路径、操作就绪条件和官方安装入口；检测后端主机，不启动或安装工具 |
| GET | `/api/providers` | `{image: ProviderInfo[], model3d: ProviderInfo[], tts: ProviderInfo[]}` |
| GET | `/api/capabilities/status` | 只读能力与执行概览；不发送模型或素材生成请求，字段见下方 |

```ts
type Role = { id: string; name: string; title: string; description: string; lane: string; tools: string[]; color: string };
type Engine = { id: "godot"|"web"|"aot"|"cocos"|"unity"|"unreal"; name: string; dimensions: ("2d"|"3d")[]; available: boolean; detail: string; targets?: Record<string, EngineTargetStatus> };
type EngineTargetStatus = { supported: boolean; configured: boolean; connection: "not_required"; available: boolean; detail: string; actions: { validate: boolean; run: boolean; export: boolean } };
type ProviderInfo = { id: string; name: string; configured: boolean; modes?: string[] };
```

### 能力与执行概览

`GET /api/capabilities/status` 返回 `{capabilities, summary, connection_ttl_seconds: 300, execution_scope: "current_process", checked_without_generation: true}`。`capabilities` 包含 LLM、图片、3D、AI 音效/音乐（`game_audio`）、AI 语音（`tts`）、AI 视频（`video`）、Blender、已配置 MCP 服务（`mcp`，仅公开名称/传输/启用状态，不暴露凭据或地址）与引擎项；每项含 `id / name / kind / configured / operations / connection / connection_checked_at / last_execution / executions`，AOT 另有 `targets`。`summary` 按抽象外部能力槽聚合（7 类内置能力 + 已配置 MCP 服务），供生态开发、技能/专家编辑器与试运行体检使用。

`operations` 的值为 `true / false / null`，分别表示支持、不支持、未声明；`connection` 为 `unknown / reachable / unreachable / not_required`。连接观察过期或配置改变后不沿用旧成功状态。执行记录按能力、操作、目标和配置区分，后台重启后概览清空，原有任务日志仍保留。

`last_execution` 可以为 `null`；非空时包含 `operation / target / project_id / dispatched / status / error_code / error_category / uncertain / artifacts / usage / elapsed_ms / finished_at`。`status` 为 `succeeded / failed / cancelled`。配置、连接、操作支持与最近结果相互独立，不能用这些记录代替当前工程版本的 QA 证据。详见 [能力状态与交付](capabilities-and-delivery.md)。

### Settings 结构

```ts
type Settings = {
  llm: { base_url: string; api_key: string; model: string; vision_model: string; temperature: number; max_tokens: number;
         max_retries: number; max_stream_retries: number; explicit_cache: boolean;
         model_limits: ModelLimit[]; model_prices: ModelPrice[];
         role_models: { producer: string; engineer: string; qa: string; summary: string } };
  image: { default: "dashscope"|"openai"|"comfyui";
           dashscope: { api_key: string; model: string; base_url: string };
           openai: { api_key: string; base_url: string; model: string };
           comfyui: { base_url: string; checkpoint: string; workflow_path: string } };
  model3d: { default: "parametric"|"tripo"|"meshy"|"hunyuan3d_local";
             tripo: { api_key: string }; meshy: { api_key: string }; hunyuan3d_local: { base_url: string } };
  engines: { godot_path: string; blender_path: string; cocos_creator_path: string; unity_path: string; unreal_path: string;
             browser_path: string; node_path: string; godot_source: string; cocos_source: string;
             wechat_cli_path: string; wechat_automator_path: string;
             android_sdk_path: string; android_java_path: string; android_gradle_path: string; android_studio_path: string;
             android_serial: string; android_avd: string };
  concurrency: { tasks: number; llm: number; image: number; model3d: number; blender: number; engine: number };
  agent: { max_steps: number; max_fix_rounds: number; max_replans: number };
  creation: { engine: "web"|"dsl"|"godot"|"aot"|"wechat"|"android"|"cocos"|"unity"|"unreal"; dimension: "2d"|"3d"; mode: "auto"|"team"|"expert"; quality: "medium"|"high"|"very_high"|"maximum"|"ultra"|"low"; project_directory: string };
  appearance: { theme: "light"|"dark"|"system"; reduce_motion: boolean };
  memory: { enabled: boolean; items: {id: string; text: string; enabled: boolean}[] };
};
```

配置在校验通过后原子写入；无效值返回 422，磁盘和运行中配置均保持原值。并发范围 1–16、步数 1–100、修复轮数 0–5；记忆最多 50 条，每条 500 字，不允许重复 ID 或重复正文。旧配置自动合并新增字段的默认值。

模型能力表与价格表均默认空列表、最多 50 行；备份导入/导出保留它们：

```ts
type ModelLimit = { pattern: string; context_window: number; max_output: number;
                    vision?: boolean|null; tools?: boolean|null; reasoning?: boolean|null };
type ModelPrice = { base_url: string; model: string; currency: string;
                    input: number; output: number; cache_read?: number|null; cache_write?: number|null; source?: string };
```

能力 `null`/省略为未声明，`false` 在发送前拦截不兼容请求。能力表以不区分大小写的模型名子串匹配，第一条生效；同一匹配串不可重复。上下文窗口为 4096–4000000 整数，输出上限为 256–1000000 整数。旧记录中的显式 `vision=false` 会开始限制图片输入。

价格按模型完整名称和服务地址精确匹配（忽略末尾 `/`），相同地址/模型不得重复。地址须为不含凭据、查询参数、fragment 的 HTTP(S) URL；币种为三个大写字母。单价为每百万 Token 的有限数字 0–1000000，0 表示明确免费；缓存单价留空为未知。服务不提供内置报价，不换汇，也不实施硬性费用上限。每次调用保存 `pricing: ModelPrice|null`，后续改价不影响历史。

`GET /api/projects/{pid}/usage` 的合计、运行、任务会话、模型 bucket 新增 `costs: {currencies: {[currency]: {amount, calls}}, unpriced_calls, reasons}`。不同币种独立累计；`reasons` 为无法估算的请求数，键包括 `price_missing`、`request_unconfirmed`、`usage_missing`、`usage_invalid`、`cache_usage_missing`、`cache_price_missing`。计价口径与统计范围见 [用量与成本](workspace-runtime.md#用量与成本)。

每个 bucket 的 `calls` 统计逻辑调用，`network_attempts` 累计已记录的实际 HTTP 尝试（含重试），`unknown_attempt_calls` 统计缺少尝试数的调用。输入和输出分别累加已报告的值。`cached_tokens / cache_covered_prompt_tokens` 为有缓存明细的输入命中率，`cache_reported_calls` 统计提供有效明细的调用。缓存明细覆盖的输入占全部已报告输入的比例，可以由 `cache_covered_prompt_tokens / prompt_tokens` 计算。

前端只提交实际变化的字段，避免调整温度或记忆总开关时覆盖其他窗口修改的模型与记忆列表。手动修改服务地址、应用服务商预设或导入不同服务地址时，会清空对应表单密钥。连接测试中的 `api_key: "***"` 只能用于已保存的同一服务地址（忽略末尾斜杠），不同地址返回 422，且不会发出模型请求。记忆列表本身仍按完整列表更新。

后端对所有带 `base_url` 和 `api_key` 的服务配置实施相同绑定：地址改变且未显式提供新密钥时清空旧密钥，省略 `api_key` 或传 `***` 都不会继承旧值。直接调用设置更新 API 也适用。`llm.vision_model` 同样跟随地址：地址改变且同一次更新未指定它时清空，空值表示视觉请求沿用主模型（默认的 `qwen-vl-max` 只在百炼可用）。设置页的服务商预设会同时填入该服务的视觉模型。

模型列表使用 OpenAI 兼容的 `{data: [{id: string}]}` 响应，过滤空 ID、非字符串和超过 200 字的 ID，去除首尾空白并按服务返回顺序去重。请求不运行模型、不修改配置；连接超时 3 秒，总超时 8 秒，不跟随重定向。`localhost` 和回环 IP 地址允许不配置 API Key。未配置或鉴权失败返回 400，地址无效返回 422，服务不支持、网络失败或返回格式不兼容返回 502，超时返回 504；错误仅含安全的中文 `detail`。前端始终保留当前模型，并允许手动填写模型名称，兼容未提供列表接口的服务。

## Skill 与知识库

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/skills` | 内置、自定义、插件及技能包技能列表，含指令、启用状态与版本。可选查询参数 `project_id`、`team_id` 叠加对应范围的技能和组合启用状态，组合来源为 `project_presets`、`team_presets`；同时传入时引擎须一致。技能包条目另有 `pack: {id, name, label, license, homepage, original?}`（`original: true` 表示若境原创的技能包，没有第三方上游）、`category`、`category_label`、`upstream`、`references` |
| GET | `/api/skills/presets?engine=web` | 返回当前引擎可用的游戏技能组合 `[{id, title, group, available, skills: [{id, name, roles}]}]`，不含技能正文。无效引擎返回 422 |
| POST | `/api/skills` | 创建自定义技能，返回 201 |
| PUT | `/api/skills/{id}` | 更新自定义技能，须提供 `expected_version` |
| PATCH | `/api/skills` | `{ids: string[], enabled: boolean}` 批量启停技能包中的技能（1–200 个），返回更新后的条目；包含其他技能时返回 422 |
| PATCH | `/api/skills/{id}` | `{enabled: boolean}` 启停技能，内置技能也支持 |
| DELETE | `/api/skills/{id}?version=N` | 删除自定义技能，内置技能不可删除 |
| GET | `/api/knowledge` | 知识列表，包含最近 20 次历史修订 |
| POST | `/api/knowledge` | 创建知识，返回 201 |
| PUT | `/api/knowledge/{id}` | 更新知识及状态，须提供 `expected_version` |
| DELETE | `/api/knowledge/{id}?version=N` | 删除知识与修订历史，运行快照保留 |
| POST | `/api/knowledge/{id}/restore` | `{version, expected_version}` 将历史修订恢复为新版本，返回完整 `Knowledge` |
| POST | `/api/context/preview` | `{prompt, project_id?: string|null}` 返回与新任务相同结构的上下文快照，不启动任务、不调用模型 |

```ts
type SkillCapability = { id: "image"|"model3d"|"blender"|"sfx"|"music"|"tts"|"video"|`mcp:${string}`; required?: boolean; fallback?: string };
type SkillFields = { name: string; description: string; instructions: string;
  roles: string[]; engines: string[]; enabled: boolean; activation?: "always"|"on_demand";
  capabilities?: SkillCapability[] };
type Skill = SkillFields & { id: string; builtin: boolean; version: number; updated_at?: string };
type KnowledgeFields = { title: string; content: string; source: string; tags: string[];
  project_id: string|null; status: "draft"|"published"|"archived" };
type KnowledgeVersion = KnowledgeFields & { id: string; version: number; created_at: string; updated_at: string };
type Knowledge = KnowledgeVersion & { history: KnowledgeVersion[] };
```

每类自定义内容最多 100 条。Skill 指令最多 8000 字，可在 18 个岗位和 9 种引擎中指定适用范围，`roles` 或 `engines` 为空时对应维度适用全部。自定义 Skill 的 `activation` 默认为 `on_demand`。内置基础方法的加载方式由各条目的 `activation` 指定，随包方法和插件技能按需加载。可选字段 `capabilities` 最多声明 20 项抽象外部能力（内置能力或 `mcp:<服务ID>` / `mcp:<服务ID>/<工具名>`，不允许重复、不存凭据），用于运行时注入可用性提示与降级方案；SkillHub 导出/导入会以只读元数据 `ruojing-capabilities` 保留并严格校验该字段。保存或启用常驻 Skill 后，若某位专家在某引擎下的常驻正文合计超过 6000 字，返回 422 并拒绝修改；知识正文最多 16000 字，标签最多 12 个，`roles` / `engines` 为空时适用全部专家与引擎（旧数据没有这两个字段时按空处理）。发布知识须填写来源；`project_id: null` 适用于全部项目，指定 ID 必须对应现有项目。编辑与删除的版本不匹配返回 409，未知内容返回 404。

检索预览使用已保存配置：未指定项目时采用默认创作引擎，仅检索全局文档；指定项目时也包含该项目已发布的文档。全局文档须与需求关键词相关，项目文档作为项目规范优先。预览结果与实际任务的快照一致，包含 Skill、记忆、整段提供的本项目知识（`knowledge`）与知识目录（`knowledge_catalog`）；选择特定 Skill 的实际任务会进一步限制技能范围。恢复历史版本也验证原项目是否仍存在，已删除的项目范围须通过编辑重新选择，恢复不会改写旧任务快照。

运行新增 `context: {captured_at, skills, skill_catalog?, memories, knowledge, knowledge_catalog, omitted_knowledge, omitted_skills}`：显式选择或专家团绑定的 Skill 放入 `skills` 整段注入；未选择时 `skills` 为已启用且适用于引擎的常驻 Skill，按需 Skill 冻结进 `skill_catalog`（最多 60 条，`omitted_skills` 为舍弃数），专家通过 `use_skill` 工具按需加载，加载记录见运行的 `skill_loads` 与 `skill.loaded` 事件。技能包 Skill 附带的资料用 `use_skill` 的 `reference` / `offset` 参数读取，读取记录见运行的 `skill_reference_reads`（详见 expert-runtime.md）。已发布且适用于项目与引擎的知识按 BM25（标题、标签加权）排序：本项目知识合计 6000 字内整段放入 `knowledge`，其余（含超出额度的本项目知识）连同正文冻结进 `knowledge_catalog`（最多 20 条，附 `digest` 摘要），提示词只列目录，专家用 `search_knowledge` / `read_knowledge` 按需读取，读取记录见运行的 `knowledge_reads` 与 `knowledge.read` 事件（详见 expert-runtime.md）。每个专家会话的 Skill 指令预算为 24000 字，知识读取预算另计 24000 字。上下文随运行持久化，并传入制作人与专家提示词；不改变现有工具权限。后续知识或设置修改不影响已有快照。知识快照不携带修订历史；旧版运行的 `knowledge` 是按需求截取的片段，节选条目标记 `truncated: true`。

## 专家团与扩展

| 方法 | 路径 | 说明 |
|---|---|---|
| GET / POST | `/api/teams` | 列出 / 创建自定义团队 |
| PUT / DELETE | `/api/teams/{id}` | 编辑 / 删除团队，采用相同的 `expected_version` / `?version=N` 冲突检查 |
| GET / POST | `/api/extensions/mcp` | 列出 / 添加 MCP 配置；返回的环境变量与请求头值为 `***` |
| PUT / DELETE | `/api/extensions/mcp/{id}` | 编辑 / 删除 MCP 配置，检查版本 |
| POST | `/api/extensions/mcp/{id}/test` | 初始化并发现工具，返回 `{tools, truncated, protocol}`，最多 100 个工具；允许测试未启用服务 |
| GET / POST | `/api/extensions/plugins` | 列出 / 导入若境 JSON 插件清单 |
| POST | `/api/extensions/plugins/preview` | 校验并预览清单，不安装技能或其他贡献 |
| GET | `/api/extensions/project-types` | 列出已启用插件的项目类型，含 `id`、`name`、`engine`、`dimension`、`plugin_name` |
| PATCH | `/api/extensions/plugins/{id}` | `{enabled, expected_version}` 启停插件及其技能 |
| DELETE | `/api/extensions/plugins/{id}?version=N` | 卸载插件；已创建项目文件与历史任务不受影响 |
| GET / PATCH | `/api/extensions/blender-rt` | 读取 / 启停 Blender 实时通道 `{enabled, expected_version}`，返回 `{enabled, version, updated_at, backend_url}`；默认关闭，启用后 3D 建模师才获得 `blender_rt_*` 工具 |
| POST | `/api/extensions/blender-rt/test` | 只读调用 dsh-blender-plugin 后端 `/doctor`，返回 `{summary, protocol, ping_ms}`；Blender 未就绪时 400 并给出修法，允许在启用前检测 |
| POST | `/api/extensions/blender-rt/start` | 需 creator 鉴权。后端连接被拒绝时先自动补启动内置 Node 后端（最多约 12 秒），再启动 Blender GUI、加载内置 addon 并 Connect（最多约 90 秒）；已有健康连接则复用。返回 `{summary, protocol, ping_ms, launched, pid}`，失败为 400，不改变 AI 启用状态。超时保留 GUI，重复请求不会重复启动；检测接口仍不会启动进程 |

`TeamInput`：`{name, description, engine, instructions, members: [{role, instructions}], skill_ids: string[], skill_presets?: string[], capabilities?: CapabilityId[], enabled, expected_version?}`。角色不可重复，只允许适用于所选引擎的成员，必须包含 `producer`、`qa` 及对应工程师。Web / DSL 团队自动补齐只读试玩角色 `playtester`，其他引擎不接受该角色。绑定单项 Skill 必须存在且与引擎及成员兼容；`skill_presets` 为按需组合 ID，默认空数组，按顺序去重。未知或不兼容组合返回 422。`capabilities` 声明团队融合的抽象外部 API（内置能力或 `mcp:*`），运行时按实时就绪状态与工作空间策略注入提示词，不绕过用户生成开关、工作空间共享 MCP 策略或未信任 MCP 审批。

`MCPInput`：`{name, description, enabled: false, transport: "http"|"stdio", url, command, args: string[], env: Record<string,string>, headers: Record<string,string>, roles: string[], expected_version?}`。`roles` 为空表示所有专家。保存不连接服务；鉴权值 `***` 仅在目标未变且已有该配置项时保留原值，清空字典移除鉴权。HTTP 使用 Streamable HTTP，stdio 直接运行可执行程序（按 PATH/PATHEXT 解析，Windows 上可直接填 `npx`、`uvx`），跳过 stdout 中的非 JSON 日志行，结束时清理整个进程树；每次操作独立连接，超时 60 秒。工具执行时再次检查启用状态与专家范围。

插件清单要求 `name`、`description` 及至少一项扩展内容。`version` 默认为 `"1.0.0"`。每个插件最多提供 20 个 Skill（`skills`）、20 个画布模板（`canvas`）、12 个面板（`panels`）、12 个项目类型（`project_types`）和 8 个 MCP 连接（`mcp_servers`）。Core 最多保存 30 个插件。安装结果中的 `manifest_version` 保存清单版本，`version` 是启停与卸载时校验的整数版本。

`host_api_version` 声明所需的宿主 API 主版本，当前为整数 `1`。省略时按 v1 读取。安装预览和直接安装在版本不兼容时均返回 422，并说明所需版本和当前版本。

`panels` 项为 `{key, name, html}`，在隔离 iframe 内运行。`project_types` 项为 `{key, name, engine, dimension, files}`，其中 `files` 把工程相对路径映射到 UTF-8 文本。这两类条目的 `key` 均匹配 `^[a-z][a-z0-9_-]{0,39}$`。向 `POST /api/projects` 提交项目名称、所选类型的 `engine` 和 `dimension`，并将类型列表返回的 `id` 传入 `plugin_type`，即可创建带这些文件的项目。重试同次创建时复用相同 `request_id`。MCP 连接沿用 `MCPInput`，每个新连接初始为停用且未信任，凭据由创作者在本机配置。[可导入的插件示例](usage-guide.md#6-生态与扩展)

`POST /api/projects/{pid}/runs` 可传 `team_id` 选择已启用且引擎匹配的专家团。自动匹配时，项目和团队组合按技能 ID 去重，再按参与岗位筛选，优先进入按需目录。显式指定或团队绑定了单项方法时，只将这些单项按职责整段注入；团队组合中其余适用方法仍可按需加载。传 `skill_ids: []` 本次关闭全部 Skill，包括组合和团队绑定项。运行返回 `team_id` 和 `context.team` 快照，制作人派工和 QA 修复均按该次团队分工执行。

## 存储管理

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/storage` | 本机磁盘信息、若境数据目录占用与项目明细 |
| POST | `/api/storage/clean` | 仅清理 `RUOJING_HOME/cache` 中的普通文件，返回 `{cleaned_bytes, skipped_entries, failed_entries}` |

统计返回 `total_bytes` / `available_bytes`（数据目录所在磁盘的总容量 / 可用空间）、`used_bytes`（若境目录内文件大小之和）、`project_bytes`（项目文件与运行记录，不含 assets）、`asset_bytes`（各项目 assets 目录）、`cache_bytes`（应用 cache 目录）、`other_bytes`（设置、能力库等）；四项分类互不重叠且合计等于 `used_bytes`。按文件逻辑大小统计，不包含目录元数据。`usage_by_project: [{project_id, name, bytes}]` 包含每个项目的资源，按占用降序排列；元数据损坏或缺失时仍统计文件夹，以项目 ID 显示名称。`data_path` 为实际数据目录，`skipped_entries` 为跳过的链接或不可访问项数；统计期间文件可能变化。

清理不跟随符号链接或 Windows junction，不处理项目文件、生成资源、运行记录、设置、引擎缓存或其他位置的临时文件；不存在缓存目录时返回 0，不删除空目录。清理失败的文件保留并计入 `failed_entries`，未访问的项计入 `skipped_entries`，`cleaned_bytes` 只计入成功删除文件的逻辑大小。有专家任务运行时返回 409；磁盘信息不可读时统计接口返回 503。

## 规则画布

菜单「画布」把一个游戏表示为节点工作流：`game`（玩法与胜负条件，终点）、`params`（数值表）、`entity`（角色 / 道具）、`level`（关卡）、`rule`（当…则…）与 `note`（便签，不同步）。数值项可带 `binding: {file, anchor}`，`anchor` 是源码中唯一出现的一段原文，其最后一个数字 / 布尔字面量就是该值。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/projects/{pid}/canvas` | `{doc, revision}`；未建过画布时 `doc` 为 null。文档存于项目目录 `canvas.json`，不属于游戏工程、不随游戏导出 |
| PUT | `/api/projects/{pid}/canvas` | `{doc, expected_revision}` 比较交换保存；版本不符返回 409，避免两个窗口互相覆盖 |
| POST | `/api/projects/{pid}/canvas/extract` | `{model_policy?}`；模型读主游戏源码（跳过 `trial/`）生成节点 `{nodes, edges: [[from, to]], source, warning, usage}`；每个 binding 都在源码中重新校验，值以源码为准。模型不可用或输出无效时退回扫描顶层大写常量（`source: "scan"`） |
| POST | `/api/projects/{pid}/canvas/apply` | `{changes: [{id, file, anchor, kind, value}], label}` 按锚点改写字面量，不经过模型；每个文件一次比较交换写入，锚点不唯一或找不到的项逐项返回错误。有写入时发布 `file.updated` 并记录 `kind: "canvas"` 的版本 |
| POST | `/api/projects/{pid}/canvas/assist` | `{instruction, nodes, context, skill_ids?, knowledge_enabled?, model_policy?}` 让模型只修改选中的节点，返回 `{summary, changes, new_nodes, usage}` 供用户确认；数值项的 binding 只保留原节点已有的，模型不能把数值指向其他源码。Skill、长期记忆与知识库经运行上下文冻结后注入 |
| POST | `/api/projects/{pid}/canvas/compile` | `{node_ids?}` 干跑：按连线与节点 `exec.group` 把画布编译成 `{tasks, groups, warnings, doc_revision, node_ids, game_node_id}`，复用运行时 task 形状并校验依赖环。可传查询参数 `team_id`，按运行时所选团队校验岗位和技能组合；不调用模型、不启动运行 |
| POST | `/api/projects/{pid}/canvas/run` | `{node_ids?, prompt?, team_id?, skill_ids?, quality?, knowledge_enabled?, review_plan?}` 编译并启动专家团运行；返回 `{run_id, canvas: {doc_revision, node_ids, groups, tasks: [{id, node_ids}]}, warnings}`。节点级重跑也调用此端点（只传失败节点的 `node_ids`） |

节点可带可选 `exec: {role?, skill_ids?, model?, tools?, group?, retries?, approval?}`：`role` 指定执行专家，`group` 把同一连线分组再拆成任务，`skill_ids` / `tools` 记录该节点所需的扩展能力。画布 AI 调用使用 `llm.role_models.canvas`（留空沿用主模型）与 `model_policy`（fast / balanced / quality → `task_models.routing` / `focused` / `complex`），用量记入项目 `usage_extra.json`（`canvas_extract` / `canvas_assist`）。

`/canvas/run` 生成的任务保留 `canvas_node_ids`；运行时 `task.status` 事件会带上该字段，前端据此更新节点上的排队 / 运行 / 完成 / 失败状态。运行完成或失败后，前端只把任务成功且运行期间未被编辑的节点回填为 `synced`，避免把失败或并发编辑误标为已同步。

前端「同步到游戏」先用 `/apply` 写入带锚点的数值，再把规则、描述、新增 / 删除节点与未关联源码的数值整理成任务说明，通过 `POST /api/projects/{pid}/runs` 交给与项目引擎对应的工程师（`mode: expert`，`web_engineer` / `godot_engineer` / `engine_engineer`）或专家团。

右侧栏的「预览台」复用 `GET /api/projects/{pid}/preview` 的能力地址试玩游戏（404 表示尚无可试玩页面），并订阅项目 WebSocket 决定何时刷新：`file.updated` / `project.restored`（直写数值、恢复版本）立即重载；专家运行中的 `file.changed` 只标记为待刷新，等 `run.status` 进入终态后统一重载一次。试玩中的运行错误与项目试玩页一样经 `POST /api/projects/{pid}/console` 记入日志，可一键交给工程师修复。侧栏宽度可拖动，宽度、画面比例与自动刷新开关保存在 localStorage。

画布编辑交互参考 Dify 工作流画布的设计（未复制代码），全部在前端完成、只改节点坐标与连线，经同一个 PUT 自动保存，均可撤销：右键菜单（空白处 / 节点选区 / 连线）、多选对齐与等距分布、拖动吸附辅助线（Alt 关闭）、方向键微移、「整理布局」（Ctrl+O，按依赖深度分列，游戏节点在最右，便签放到图下方）、选中连线后在中点插入规则、缩放菜单与预设（Shift+1 / Shift+5 / Ctrl+1）、可开关的小地图（`ruojing.canvasMinimap`）。纯逻辑在 `web/src/canvas.ts`（`snapMove`、`alignRects`、`organize`、`insertOnEdge`、`minimapFrame`），由 `web/tests/canvas.test.ts` 覆盖；浏览器验收脚本为 `core/scripts/verify_canvas_ui.mjs`，截图与检查结果写入 `.validation/canvas-browser-<时间戳>/`。

## 项目

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/projects` | `Project[]`（按更新时间倒序） |
| POST | `/api/projects` | 新建 `{name, engine, dimension, description?, quality?, parent_directory?}` → `Project` |
| POST | `/api/projects/open` | 接入已有工程 `{name, engine, dimension, directory, description?, quality?}` → `Project`；不写入模板 |
| GET | `/api/projects/{pid}` | `Project` |
| GET | `/api/projects/{pid}/doctor?task=auto&scope=expert` | `task` 选择 `auto`、`playtest`、`blender` 或 `engine`。`scope` 选择 `expert`、`canvas` 或 `team`。`models[]` 返回角色、模型、覆盖来源和画布节点编号，`checks[]` 同时检查该模型的工具能力、近期连接记录和本机依赖。 |
| PATCH | `/api/projects/{pid}` | `{name, description?}` 修改资料；不修改引擎或维度 |
| GET | `/api/projects/{pid}/download` | 下载工程源码 ZIP；有活动制作任务时返回 409 |
| GET | `/api/projects/{pid}/transfer` | 导出 v2 创作归档，导出期间项目发生变化时返回 409 |
| POST | `/api/projects/transfer` | 请求体为 v1 或 v2 归档的 ZIP 字节，成功返回 201 和恢复的项目，编号冲突返回 409 |
| GET | `/api/projects/{pid}/undo-run` | 获取最近一轮可撤销的文件、冲突和校验值，无候选时返回 null |
| POST | `/api/projects/{pid}/undo-run` | 提交 `{version_id, expected_revision, decisions}`，按路径为每个冲突指定 `keep` 或 `restore`，成功返回 `{version, backup_id}`，清单已过期时返回 409 |
| GET | `/api/projects/{pid}/artifact?path=` | 下载相对 `game/` 的构建产物，目录及 `build/` 下的 HTML 所在目录打包 ZIP |
| DELETE | `/api/projects/{pid}` | 删除内部项目数据；自选目录中的源码保留 |
| GET | `/api/projects/{pid}/assets` | `Asset[]` |
| GET | `/api/projects/{pid}/files` | 游戏工程文件树 `FileNode[]`（相对 `game/`） |
| GET | `/api/projects/{pid}/file?path=` | `{path, content, revision, truncated}`（UTF-8 文本文件） |
| PUT | `/api/projects/{pid}/file?path=` | `{content, expected_revision}` 保存已存在的文本文件，返回最新文件快照 |
| POST | `/api/projects/{pid}/uploads` | 用户附件 `{name, data}`（`data` 为 base64，≤ 20 MB；仅图片 png/jpg/webp/gif、模型 glb/obj/fbx、音频 mp3/wav/ogg、文本 txt/md/json/csv，其他类型 415）→ `Asset`（`source: "upload"`），同时推送 `asset.created`。上传 PNG 特效图集时提供 `pixel_effect` 帧信息，可同时传 `request_id` |
| POST | `/api/projects/{pid}/images` | 直接生图 `{prompt, purpose?, size?, provider?}` → `Asset` |
| POST | `/api/projects/{pid}/speech` | 将 `{text, provider?}` 合成为项目音频资产并返回 `Asset`。服务商可选 `fishaudio`、`minimax`、`volcengine`、`qwentts`，省略时使用 `tts.default` |
| POST | `/api/projects/{pid}/models` | 直接建模 `{mode:"parametric"|"text"|"image", prompt, image_asset_id?, provider?}` → `Asset` |
| POST | `/api/projects/{pid}/build` | `{action:"detect"|"open"|"validate"|"run"|"export", target?}` → `BuildResult`；detect/open 用于本机平台工具链 |

```ts
type Project = { id: string; name: string; engine: string; dimension: "2d"|"3d"; description: string; quality?: "medium"|"high"|"very_high"|"maximum"|"ultra"|"low";
                 created_at: string; updated_at: string; preview_url: string|null;
                 directory: string; workspace_path?: string|null; source?: "created"|"existing" };
type Asset = { id: string; kind: "image"|"model"|"audio"|"file"; name: string; path: string; url: string;
               preview_url: string|null; source: string; prompt: string; meta: Record<string, any>; created_at: string };
type FileNode = { path: string; name: string; type: "file"|"dir"; size?: number; children?: FileNode[] };
type BuildResult = { ok: boolean; action: string; log: string; artifacts: string[]; url?: string|null; target?: string|null; error_code?: string|null; usage?: Record<string, number>; details?: Record<string, unknown> };
```

`engine: "dsl"` 为编译到 Web 与 Godot 的试点引擎，工程师角色 `dsl_engineer`。`dsl_check({})` 返回带源文件行列的 RJD 诊断，`dsl_outline({})` 返回声明大纲；两者是 Agent 工具，不新增 HTTP 路由。源码支持 `.rj` 和 `.rj.ts`，生成物为 `export/web/` 与 `export/godot/`；源码写接口拒绝修改 `export/`，Agent 的文件读、列举和搜索也隐藏生成代码。`validate/run/export` 均编译当前源码；预览入口为 `export/web/index.html`。导出接受 `target: "web"`（`build/web.zip`）和 `target: "godot"`（`build/godot.zip`），其他目标返回 `UNSUPPORTED_OPERATION`。Godot 导出不调用模型：本机有 Godot 4 时会导入、无头运行，并用同一串脚本化输入与 Web 产物逐帧比对逻辑状态，结果写在 `details.verification`——`trace_matched`（轨迹一致）、`runtime_observed`（含 `extern fn`，只确认运行无报错）、`generated_unverified`（未找到 Godot，仅生成）；轨迹不一致时返回 `DSL_TRACE_MISMATCH` 且不打包。Agent 工具 `engine_export` 的 `target` 同样接受 `godot`，仅限 DSL 工程。语法、评测和限制见 [游戏 DSL](dsl.md)。

`url` / `preview_url` 是可直接访问的静态地址（`/files/{pid}/...`），对模型资产 `url` 指向 `.glb`，`preview_url` 指向渲染图（可能为空）。
网页游戏预览地址：`Project.preview_url`（如 `/play/{pid}/index.html`）。

微信/Android 的 `details.verification` 区分环境检测、源码检查、编译、打开工具与运行证据；导出目标和配置见 [本机工具链](local-toolchains.md)。这些项目的画面在官方开发工具或设备中呈现。

`parent_directory` 省略/null 时使用 `creation.project_directory`，空字符串使用应用管理目录，非空时在所选父目录中新建独立子文件夹。`directory` 为响应中的实际工程位置，不能通过编辑资料接口修改。路径约束、外部源码移除及跨磁盘历史恢复见 [项目保存位置](project-locations.md)。

`GET /api/projects/{pid}/preview` 返回 `{url}`，为当前工程发放独立 loopback 只读来源的临时访问地址；生产试玩界面使用此地址。旧的 `/play/` 地址以 307 跳转，游戏脚本不再在创作来源运行。预览 iframe 和响应同时启用 sandbox，日志经过校验后的 `postMessage` 桥传回创作页；`/files/` 产物响应禁止执行脚本。

创作 API / WebSocket 同时要求凭据并校验浏览器来源，默认允许自身来源和 localhost / 127.0.0.1 的 5173 开发界面。自定义开发入口通过 `RUOJING_CREATOR_ORIGINS` 配置精确来源，Host 通过 `RUOJING_CREATOR_HOSTS` 配置且端口必须匹配监听端口。此边界面向本机使用，不代替公网多用户身份系统。详见 [本机创作安全边界](creator-security.md)。

项目名称会去除首尾空白，长度 1–80 字，描述最多 4000 字。资料更新不改写已生成的工程内部标题。

文件快照的 `revision` 是完整原文件字节的 SHA-256，保存必须提供读取时的版本；与专家或其他窗口并发修改冲突返回 409，不覆盖当前文件。内容最多 200000 字，超长文件返回 `truncated: true`，拒绝保存节选（413）；非 UTF-8 文本或不支持的后缀返回 415。文件不存在返回 404，越界路径返回 400。写入使用原子替换，成功后更新项目时间并发布 `file.updated` 和 `project.updated`。

原文件地址 `/files/{pid}/{path}` 需要认证头或准确资源票据，支持 `?download=true` 强制附件下载。HTML、SVG、脚本等非媒体默认附件下载，响应带禁止脚本执行的 sandbox；图片、模型等通过受限票据加载，兼容前后端使用不同端口的开发环境。

源码 ZIP 只含工程及已导入工程的资源，不含设置、运行历史、资产库原件和引擎缓存；跳过符号链接与 Windows junction。构建产物下载保留目录结构，HTML 导出连同同目录依赖打包，返回 attachment 响应。

## 工作空间、白盒记忆与 Always-on

项目边界、专属技能、项目记忆（含 Dream 整理与回滚）、常驻任务、成果汇报及 IM 桥接接口见 [工作空间与长周期创作](workspace-runtime.md#api-与验证)。相关 WebSocket 事件：`project.memory`（记忆新增、修订或 Dream 整理 / 回滚，`{dream?}`）、`workspace.schedule`（常驻任务状态变化）、`workspace.report`（新汇报落地，载荷为汇报索引条目）。

`GET /api/projects/{pid}/memories` 返回 `enabled`、`items` 和 `pending_rule_changes`。每条提案的 `rule_id` 对应记忆 `id`，`rule_revision` 是提出时的修订号。审核前应核对当前记忆正文与 `revision`，并展示提案的 `run_id`、`source` 和 `source_quote`。[追踪及审核规则](workspace-runtime.md#项目规则变更)使用 `PATCH /api/projects/{pid}/memories/{mid}`，每次只提交一种操作：

```json
{"expected_revision":1,"rule_key":"跳跃高度"}
```

```json
{"expected_revision":2,"rule_change":{"proposal_id":"chg_0123456789abcdef01234567","action":"replace","source_quote":"跳跃高度改为 3 格。","replacement":"跳跃高度改为 3 格"}}
```

`rule_key` 传空字符串停止追踪。`proposal_id` 使用提案的 `id`。`replace`（替换）和 `withdraw`（仅撤回旧规则）须原样提交 `source_quote`；仅 `replace` 可传 `replacement`，省略则采用整句。`source_quote` 为 `null` 表示来源不可核实，只能提交 `ignore`（忽略）。审核使用记忆当前的 `expected_revision`，不直接套用提案创建时的修订号。修订过期、主题被占用、提案已处理或变更原话核验失败返回 409，应刷新后重新核对，不自动重试。替换或撤回后的 `rule_origin` 包含来源和生效时间 `effective_at`。

## 当前交付与固定版本验证

`GET /api/projects/{pid}/delivery` 返回 `accepted`、`state`（unverified/checking/passed/failed/incomplete/stale）、`reason`、当前证据与文件修订、检查修订、所属运行／版本及清单结果。当前判定按项目持久 `admission_sequence` 选择最近提交，运行列表的分页顺序保持原协议。历史通过不能覆盖新失败或恢复边界。

`GET /api/projects/{pid}/game-health` 只读返回 `current_revision`、`checked_revision`、`run_id`、`state`、`reason`、`goal` 与 `checks[]`。单项含 `id`、`title`、`status`（`passed`、`failed`、`unverified`、`stale`、`not_applicable`）、`source`、`detail`、`next_step`。工程文件按当前目录检查；引擎、验收与试玩按最终记录核对，浏览器证据需匹配运行、版本、清单、原始报告和截图。缺失或无效的证据不计为通过，真人体验不自动判定。体检不创建运行、不改写交付状态、不计算总分。项目或交付记录不存在返回 404，读取冲突返回 409。

`POST /api/projects/{pid}/verifications` 请求 `{request_id, expected_revision, acceptance, source_run_id?, max_run_tokens?}`，返回 201 与固定检查运行。支持 Web 工程以及 DSL 已生成的 Web 目标。DSL 的 `delivery.target` 为 `web`；存在 `build_issue` 时先调用项目 `/build`（`action: validate`）生成网页，缺少有效构建的验证／发布请求返回 409。须明确设备和覆盖流程，清单标记为事后固定。只读试玩 → QA，跳过工程初始化和自动修复，不改创作偏好；沿用取消、预算和恢复接口，拒绝运行中追加要求。相同请求返回原运行；版本变化、项目忙碌或请求内容冲突返回 409。通过仅表示选定范围通过，详见 [Web 交付闭环](web-delivery.md)。

项目创建与本地附件上传新增可选 `request_id`（1–120 个字母、数字、`_ . : -`）。同一编号在产生副作用前持久预留资源身份，响应丢失及重启后可重试。不同内容、资源删除／改变或结果无法安全确认返回 409，不覆盖或另建副本。未传编号沿用旧接口行为，详见 [创建恢复](creation-recovery.md)。

#### 关联特效

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/effects/recommend` | `{dimension, context, project_id?, presets}` → `{matches: [{id, usage}]}`。按需求推荐最多三项，`id` 来自传入的预设列表 |
| POST | `/api/effects/remix` | `{dimension, context?, project_id?, preset, prompt}` → `{composition, summary, usage}`。返回经过校验的可编辑特效工程 |

`preset` 包含 `id`、`name`、`kind`（`pixel`、`2d` 或 `3d`）、`description` 和 `loop`。传 `project_id` 时模型用量记录在对应项目。改作烘焙后随 `pixel_effect` 上传，保留 `composition` 和原预设的 `reference_effect_id`。制作请求的 `attachments` 可以为特效资产指定 `effect_usage`，最多 240 字。若境冻结本轮帧信息和播放用途并提供给专家。`import_asset` 将图集和同名动画 JSON 写入工程。

## 运行（专家团队）

项目内多聊天及上下文续接见[项目聊天](project-conversations.md)。`POST /runs` 可传 `conversation_id`，省略时进入默认聊天；新运行返回聊天编号与提交序号，历史快照保存在 `context.conversation`。`GET /runs/page` 可用 `conversation_id` 筛选，筛选后按聊天提交顺序倒序分页，游标绑定项目和聊天。

专家团运行的详情还包含 `acceptance`（本次目标、范围、逐项方法与 Web 覆盖）、`acceptance_history`（用户补充要求前的清单）；QA 报告增加 `contract_hash` 和 `acceptance_results`，每项记录 `status`、`detail`、`evidence` 和 `revision`。事件 `acceptance.updated` 推送清单与修订历史，`plan.created` 同时携带最终 QA id。创作清单由制作人规划工具提交；独立事后检查使用上述固定版本验证入口，仍通过实际证据门禁。详见[按制作任务验收](task-acceptance.md)。

`acceptance.criteria[]` 支持 `json_valid`（`path`）、`json_keys`（`path`、`keys`）、`asset_refs_valid`（`path`、`field`）三种只读检查。`playtest` 项可选 `expect: {area, source?, path?, operator?, value?}`，由运行时按清单项 `id` 对照各设备的原始试玩记录。字段组合、限制及示例见[声明配置、资源与试玩断言](task-acceptance.md#声明配置资源与试玩断言)。

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/projects/{pid}/runs` | 接受 `prompt`、`mode`、`runtime`、`role`、`team_id`、`skill_ids`、`quality`、`review_plan`、`goal_mode`、`knowledge_enabled`、`attachments`，及可选的 `request_id`、`channel` → `Run`。`native`、`codex`、`claude_code` 支持全部四种模式。`jiuwenswarm` 和 `deepseek_harness` 仅支持 `agent`。团队或自动模式开启计划确认且关闭目标模式时进入 `awaiting_approval`。附件最多 10 个，`asset` 引用资产 id，`file` 引用工程内相对路径，不存在或越界返回 400。若境保存版本快照并注入专家上下文 |
| GET | `/api/projects/{pid}/runs` | `Run[]`（不含 events，也不读取各运行的事件日志） |
| GET | `/api/projects/{pid}/runs/page?limit=30&cursor=...` | `{items: RunSummary[], next_cursor: string\|null}`；limit 1–100，按 `(created_at,id)` 倒序；摘要省略上下文、任务结果及事件，文本最多 1000 字符；无效/跨项目游标返回 400，limit 越界返回 422 |
| GET | `/api/projects/{pid}/runs/active` | 全部 queued/planning/running/awaiting_approval/interrupted 的 `RunSummary[]`，不受历史分页限制 |
| GET | `/api/runs/{rid}` | `Run`，含最近 500 条 `events`；等待确认时 `plan_proposal` 为 `{round, max_rounds, summary, tasks, acceptance, questions, history}`，否则为 null |
| POST | `/api/runs/{rid}/pause` | 请求主动暂停并返回 `{ok:true}`。运行保存 `pause_reason=user_pause`，到达检查点后状态为 `interrupted`。重启后等待显式 `resume`。 |
| POST | `/api/runs/{rid}/cancel` | 取消 |
| POST | `/api/runs/{rid}/steering` | `{text, request_id, memory_scope?}` → `SteeringInput`。向当前运行补充要求，等待确认计划时返回 409 |
| PATCH | `/api/runs/{rid}/steering/{sid}` | `{text, memory_scope?}` → `SteeringInput`。修改尚未被专家读取、也未安排任务的补充要求 |
| DELETE | `/api/runs/{rid}/steering/{sid}` | → `SteeringInput`（`status: "withdrawn"`）；撤回尚未被读取或安排的补充要求 |
| POST | `/api/runs/{rid}/plan` | `{action:"approve"|"revise", feedback?, answers?: {问题id: 选项下标}}`；选择非推荐选项或填写意见即重新规划，最多修改 3 次；非等待状态返回 409 |
| POST | `/api/runs/{rid}/resume` | `{resolutions?: [{session_id, key, decision, value?}], max_run_tokens?: integer}` → `Run`；`decision` 为 retry、skip、answer、reconnect 或 allow_run。`answer` 只用于 `ask_user` 且必须带非空 `value`；`allow_run` 只用于带 `run_grantable` 的审批，允许本次调用并在本次运行内不再询问同一工具（见 [permissions.md](permissions.md)）。预算暂停须显式提高 `max_run_tokens` 总上限（1–100000000），新值须满足 `token_budget.used + token_budget.required`，未增加/过时/不足返回 409。运行中的任务级问题可提交 answer 或 skip。仍有运行级未核对调用时返回 interrupted 与 pending_calls |

```ts
type Task = { id: string; role: string; title: string; instructions: string; depends_on: string[];
              status: "pending"|"running"|"waiting_for_user"|"completed"|"incomplete"|"failed"|"cancelled"|"skipped";
              required_artifacts?: string[]; owned_files?: string[]; waiting_calls?: Run["pending_calls"]; termination_reason?: string; steps?: number;
              tool_errors?: {call_id: string; tool: string; error: string}[];
              playtests?: PlaytestEvidence[]; experience?: ExperienceReport;
              changes?: {path: string; deleted: boolean; size: number; edits: number}[];
              result: string; error: string; artifacts: string[]; started_at: string|null; finished_at: string|null };
type Run = { id: string; project_id: string; prompt: string; mode: "agent"|"auto"|"team"|"expert"; runtime?: "native"|"codex"|"claude_code"|"jiuwenswarm"|"deepseek_harness"; role: string|null;
             tool_profile?: "dsl_repair";
             skill_ids: string[]|null;
             status: "queued"|"planning"|"running"|"completed"|"incomplete"|"failed"|"cancelled"|"interrupted";
             runtime_version?: number; resume_count?: number; recovery_error?: string;
             pending_calls?: {session_id: string; key: string; tool: string; arguments: string; reason?: 'approval' | 'question' | 'uncertain'; scope?: 'task'; run_grantable?: boolean}[]; // 完整调用参数；旧记录可无 reason
             steering?: SteeringInput[];
             final_qa_id?: string;
             plan_summary: string; tasks: Task[]; summary: string; error: string;
             created_at: string; finished_at: string|null; usage: {prompt_tokens: number; completion_tokens: number};
             events?: Event[] };
type SteeringInput = { id: string; seq: number; text: string; created_at: string; updated_at?: string;
                       memory_scope?: "auto"|"run"|"project";
                       status: "queued"|"scheduled"|"withdrawn"; received?: boolean; tasks: string[] };
```

`runtime` 省略或传 `native` 时使用若境运行时；`jiuwenswarm` 通过 `agent.jiuwenswarm_acp_command` 和 `agent.jiuwenswarm_gateway_url` 启动本机 ACP stdio 客户端并连接 Gateway，默认命令自动搜索 `jiuwenswarm-acp`、`agent-gateway-acp`，默认地址为 `ws://127.0.0.1:19001/acp`。Gateway 必须已启动。该运行时只支持单智能体模式，`permission_mode` 只接受 `auto`，且 `agent.max_run_tokens` 必须为 0，因为 ACP 没有可核算的 Token 用量。Gateway 自己管理模型、登录、工具和权限；若境内置工具权限与工作区隔离不作用于 Gateway。提交的项目 `cwd` 不保证成为 Gateway 工具的沙箱边界。超出 `agent.max_steps` 后会请求 ACP 取消，但已启动的远端工具可能继续执行。详见 [专家运行时](expert-runtime.md#jiuwenswarm-acp-单智能体运行)。

创建 CLI 专家团可提交 `{"prompt":"实现并验收金币收集规则","mode":"team","runtime":"codex","review_plan":true}`，Claude Code 使用 `"runtime":"claude_code"`。两者均支持 `agent`、`auto`、`team`、`expert`，使用 Core 所在机器的 CLI 登录与模型配置。Codex 通过 App Server 动态工具调用若境，Claude Code 使用 stream-json 和宿主内的 SDK MCP 工具桥。若境工具统一通过 `ToolRegistry` 验证。

运行详情的 `producer_sessions` 按规划或修订阶段保存 CLI 会话 ID。任务分别保存 `codex_thread_id` 或 `claude_code_session_id`。`session_model_calls` 和 `session_usage` 按若境会话记录 CLI 回报的用量。全局 `agent.max_run_tokens` 须为 0，请省略请求中的 `max_run_tokens`、`validation_brief.max_tokens` 和阶段预算。参见[使用 Codex 或 Claude Code 运行专家团](expert-runtime.md#使用-codex-或-claude-code-运行专家团)。

`deepseek_harness` 使用可选依赖 `ruojing-core[dsh]` 和 DeepSeek Harness Python SDK。Agent 设置分别配置 Provider、Model、Profile、Base URL、API Key 与 `DSH_HOME`。仅支持单智能体模式；`auto` 使用 Harness `workspace-write`，`full` 仍要求若境完全访问确认，`ask` 暂不支持。运行只可调用 Harness Profile 提供的工具，不包含若境原生工具与 MCP 桥接。SDK 用量不能核算若境总 Token 预算，因此 `agent.max_run_tokens` 必须为 0；超出 `agent.max_steps` 时会请求结束 Harness 会话，但工具调用通知可能在工具启动后才抵达。详见 [DeepSeek Harness SDK 单智能体运行](expert-runtime.md#deepseek-harness-sdk-单智能体运行)。

`skill_ids` 省略或为 `null` 时使用团队绑定的单项方法，未绑定时自动匹配；`[]` 表示本次不使用 Skill；非空列表与团队绑定项合并去重，数量上限为 `MAX_SELECTED_SKILLS`。所选单项已删除、停用、引擎不兼容、没有可接手的参与者或超出正文预算时，`POST /api/capabilities/creation` 预检返回 422，运行提交返回 400。任务保存选择及技能内容版本快照，后续修改不影响已创建的任务。

创建运行时可选 `tool_profile: "dsl_repair"`，适用于已有 DSL 工程、`mode: "expert"`、`role: "dsl_engineer"`。该次修复会话保留源码编辑、编译和试玩工具，从角色可用工具中移除素材准备与导入、素材清单、引擎导出、文件删除和委派。运行详情保存所选值，续跑沿用相同工具集。省略或传 `null` 使用常规工具集。

### 角色模型与运行中追加要求

`llm.role_models` 的四个值默认为空，空白名称沿用 `llm.model`。`producer` 用于规划、补救与补充任务安排；`engineer` 覆盖网页、Godot、通用引擎工程师；`qa` 覆盖 QA 与体验官推理；`summary` 用于上下文压缩、步数上限总结和团队交付总结。图像检查继续使用 `vision_model`，其他角色沿用主模型。各名称最多 200 字，去除首尾空白，不接受控制字符。局部更新和旧备份保留未指定的值。这些角色模型名称使用默认连接的 Base URL、API Key、温度与输出参数，每个后续请求读取最新配置；不会因指定模型不可用而自动改用主模型。

`llm.expert_connections` 接收按岗位指定的独立连接数组，例如 `[{"role":"web_engineer","model":"coder","base_url":"http://127.0.0.1:11434/v1","api_key":""}]`。提交整个数组可新增、修改或移除连接。每项使用 `GET /api/roles` 的岗位 ID，单智能体使用 `agent`。读取设置时已保存密钥显示为 `***`，设置导出会省略密钥。相同岗位和服务地址可省略密钥或回传掩码，以保留原密钥。替换地址后可为新端点提供凭据。专家独立连接优先于任务档位和角色模型名；画布显式指定和团队混合模式保持更高优先级。运行中的 `session_model_calls` 和项目环境检查在选用独立端点时附带 `connection` 字段。

追加指令只接受当前核心正在执行的 `queued/planning/running` 运行。`text` 去除首尾空白后为 1–4000 字；`request_id` 为 1–80 个英文字母、数字、下划线或连字符，客户端重试同一次发送必须复用此值。同 id 同文本返回已有条目（包括运行已结束后）；同 id 不同文本、非活动运行或超过单次运行 20 条/累计 32000 字返回 409。未知运行 404，格式错误 422，保存失败 503；保存成功才返回接收确认。

`queued` 表示已保存但尚未安排补充任务；`scheduled` 表示已纳入 `tasks` 所列的后续任务，不代表已经实现或通过验收。当前专家在推理/工具边界读取新指令，未来任务也能读取全部补充；已开始的工具完成，尚未开始的旧决策跳过。制作人对已完成工作安排必要的增量任务，团队重新进行最终 QA，Web 项目沿用体验验收。补充在交付总结阶段到达也会继续安排工作。输入与各会话消费游标持久保存；重启不重复注入已记录的消息或重放已完成工具。`run.steering` 事件携带 `{items: SteeringInput[]}` 更新列表，`agent.steered` 携带 `{ids: string[], revision: number}` 表示某专家已接收；客户端收到后把这些条目标记为 `received`，编辑与撤回按钮随即不可用。

修改与撤回只针对 `status: "queued"` 且 `received` 不为 true 的条目：专家一旦在推理边界读取（`received: true`）或制作人已安排任务（`scheduled`），只能追加新要求。修改沿用 1–4000 字限制并记录 `updated_at`；撤回后条目保留在列表中，状态为 `withdrawn`，不注入任何专家、不安排任务，也不计入 20 条/32000 字的上限。两者同样只接受活动运行：未知运行或条目 404，非活动运行、已读取或已安排返回 409，保存失败 503。

### 网页游戏制作质量

创建项目和运行时，`quality` 可填 `medium`（标准）、`high`（高）、`very_high`（极高）、`maximum`（最高）或 `ultra`（Ultra），旧项目和客户端仍可提交 `low`。无效值返回 422。新建项目省略或传 null 时使用 `creation.quality`，初始默认 `high`。运行省略或传 null 时继承项目，旧项目缺字段时使用 `high`。运行级 `quality` 只作用于该次运行，历史记录以当时保存的数据为准。

新运行保存 `quality`。网页游戏运行还保存 `production: {id, version, label, target, polish, polish_focus?, max_steps, max_fix_rounds}`，提示词、每任务步数与修复预算使用该快照。`high`、`very_high`、`maximum` 和 `ultra` 使用用户配置的 Agent 上限，在适用的 Web 团队流程中安排独立打磨。`medium` 的档次上限为每任务 20 步、1 轮修复，旧版 `low` 为 12 步、1 轮修复，各自取档次上限与用户配置中的较小值。

Web 静态检查包含入口文件资源、模块导入、CSS url/@import 资源和 Node 脚本语法（含 HTML 内联可执行脚本），忽略注释与 JSON 数据脚本。URL 查询参数和片段不参与文件名解析。无头运行仅验证启动和运行错误，不代替实际玩法验收。

### 游戏体验官与试玩证据

新 Web 团队运行保存 `playtest_version: 1` 和 `final_playtest_id`，在最终 QA 前安排实际试玩；工程修改后重新试玩。旧运行不补写此约定。也可用 `mode: "expert", role: "playtester"` 单独检查 Web 项目。

```ts
type PlaytestEvidence = {
  id: string; name: string; device: "desktop"|"mobile"; ok: boolean; revision: string;
  report_url: string; screenshots: {file: string; label: string; url: string}[];
  checks: {area: string; label: string; passed: boolean; actual: unknown}[];
  errors: string[];
  visual_review?: {observations: string; issues: string[]; limitations: string};
};
type ExperienceReport = {
  passed: boolean; summary: string; revision: string; evidence_ids: string[];
  evidence: PlaytestEvidence[]; kind: "experience";
  issues: {severity: "blocker"|"major"|"minor"; owner: string; detail: string}[];
  suggestions: string[]; unverified: string[];
};
```

`Task.playtests` 保存实际浏览器证据，`Task.experience` 保存体验结论；两者随运行快照、检查点与 `task.status` 事件提供。通过需要同一当前工程版本的桌面/手机输入、开始/控制/进展/结算/重开成功断言，以及各自截图的视觉评审。缺失、失败或过期的证据阻止最终交付；体验问题触发工程师修复、重新试玩和 QA，共用原有修复预算。

`report_url` 指向 `/files/{pid}/runtime/playtests/{evidence_id}/report.json`，追加 `?download=true` 可下载操作、观测、断言及截图索引；截图 URL 使用同一记录目录。主观建议与尚未验证内容单列，基础通过不表示游戏一定有趣或所有关卡可通关。工具协议、运行条件与边界见 [游戏体验官](playtester.md)。

### 项目回归基线

| 方法 | 创作者接口 | 输入与结果 |
| --- | --- | --- |
| GET | `/api/projects/{pid}/playtest-baselines` | `{items, limit}`，列出当前项目保留的场景定义和来源，不返回历史通过结论 |
| POST | `/api/projects/{pid}/playtest-baselines` | `{version_id, evidence_id}`，从该版本的真实成功记录保留场景；重复保留相同定义返回已有基线 |
| PUT | `/api/projects/{pid}/playtest-baselines/{baseline_id}` | `{version_id, evidence_id, expected_revision}`，明确替换；修订冲突返回 409 |

接口不接受调用者提供的步骤、文件路径或通过状态。新运行的 `project_baselines` 是提交时的快照；`baseline_results` 按基线 id 保存本次 `run_id`、基线修订 `baseline_revision`、工程 `revision`、`status`、`detail` 及实际生成的 `evidence_id/report_url`。两者随产出版本进入版本详情 `evidence`。适用范围见[按制作任务验收](task-acceptance.md#跨运行的项目回归基线)。

## Vibe Pay 商业化（本地创作后台）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/projects/{pid}/commerce` | 商品配置、游戏入口检查与独立试玩状态 |
| PUT | `/api/projects/{pid}/commerce` | `{title, description, price_cents, support}`，价格为 1～1000000 的整数分；商品 ID 固定为项目 ID |
| GET | `/api/projects/{pid}/commerce/download` | 独立商店 ZIP 快照；仅 Web 项目，运行中返回 409，未保存商品信息返回 400 |

商店包仅含必要运行时、允许类型的 Web 资源与商品配置；不复制创作后台设置、运行记录和项目私钥。客户端修改游戏后须重新导出。

### 独立玩家商店

通过包内 `payments.public_app:from_env --factory` 启动，与创作后台不是同一个服务。参见 [部署说明](../core/ruojing/payments/DEPLOY.md)。

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/store` | 商品、模式、收款就绪状态、当前浏览器订单及权益；首次建立 HttpOnly 会话 |
| POST | `/api/checkout` | 以服务端价格下单；复用待支付订单，已支付不重复下单；返回收银台 URL 与新订单恢复码 |
| POST | `/api/orders/{id}/refresh` | 仅订单所属会话可查单；5 秒间隔，已验签结果才更新权益 |
| POST | `/api/recovery` | 当前购买会话重新生成恢复码，旧码失效 |
| POST | `/api/restore` | `{code}` 找回购买，恢复码仅以哈希保存，原码只在签发响应返回 |
| POST | `/api/pay/notify` | 支付宝表单通知；验签及业务校验后原子更新，成功返回纯文本 `success` |
| POST | `/api/orders/{id}/demo-complete` | 仅 demo 模式且本机来源可用，不调用支付宝 |
| GET | `/game/{path}` | 已购买会话方可读取完整游戏及资源；禁止缓存与路径越界 |
| GET | `/trial/{path}` | 独立试玩目录，可匿名访问 |

除支付宝通知外，所有 POST 要求同源及 `X-Ruojing-Store: 1` 请求头。沙箱与生产 cookie 必须走 HTTPS。支付状态只接受验签通知或验签查单；`TRADE_CLOSED` 为终态并撤权，迟到成功通知不能重新解锁。模式、应用、收款账户及商品 ID 共同隔离数据库。

## 按任务行级差异

`GET /api/runs/{rid}/tasks/{tid}/changes` 要求创作鉴权，只读已持久化的任务修改记录。运行或任务不属于该记录时返回 404，日志无法读取返回 422：

```ts
type TaskDiffs = {run_id: string; task_id: string; incomplete: boolean; limited: boolean; changes: {
  index: number; task_id: string; role: string|null; tool: string|null; call_key: string|null; at: string;
  path: string; status: 'added'|'modified'|'deleted'; before_revision: string|null; after_revision: string|null;
  before_size: number; after_size: number; diff: string; binary: boolean; truncated: boolean; reason: string|null;
}[]};
```

`diff` 为每次成功修改的 unified diff，不是整个任务前后的工程快照。二进制、非 UTF-8、大文件及截断记录分别用 `binary / encoding / file_limit / line_limit / diff_limit` 说明；日志损坏或尾部撕裂为 `incomplete`，达到任务保存上限为 `limited`。上限与捕获范围见 [专家运行时](expert-runtime.md#按任务审阅行级差异)。接口不会调用工具或应用补丁，历史任务不补录。

## 只读运行回放

`GET /api/runs/{rid}/replay` 使用创作鉴权。现有调用方读取 32 MiB 以内的日志时仍收到版本 1 的内联响应。

```ts
type RunReplaySource = {
  version: 1;
  run: { id: string; project_id: string; prompt?: string; created_at?: string };
  source: "events.jsonl" | "legacy" | "missing";
  jsonl: string;
};
```

优先读取 `runs/{rid}.events.jsonl`，固定本次打开文件时的字节边界；正在运行时新增的事件须再次读取才能看到。缺少日志时回退到旧版运行 JSON 内的事件（`legacy`），两者都没有则为 `missing` 和空字符串。返回的运行元数据不含最终状态、任务结果和用量，前端只按播放位置之前的事件重建画面。

播放器请求 `?paged=true` 取得版本 2 目录。大于 32 MiB 的日志也自动返回该目录。响应包含冻结的字节边界 `boundary`、去重事件总数 `total`、首事件时间 `start_ms`、诊断 `warnings` 和按序号排列的 `pages`。每页记录事件数、对齐后的结束时间和按回放顺序读取的字节范围。常规页最多 512 条、512 KiB，单条超长事件独占一页，可以跨多个字节范围。

`GET /api/runs/{rid}/replay/page` 接收目录中的 `boundary` 和范围三元组对应的 `offset`、`length`、`digest`，返回最多 512 KiB 原始字节。追加日志后旧目录继续有效。分段内容改变或文件被截短返回 409，未知运行返回 404。损坏行与撕裂尾行按物理行号报告，混入其他运行或同序号内容冲突返回 422。

界面入口、播放控制及本地导入说明见 [运行回放](run-replay.md)。这是历史查看功能，不能恢复当时的工程文件，也不执行记录中的工具调用。

## WebSocket 事件

`incomplete` 是终态：表示步数耗尽、缺少必要产出、未提交 QA 或最终验收未通过；已有产出保留。
`failed` 表示至少一个任务发生执行错误。团队只有全部任务执行成功、必要文件存在、最终 QA 通过当前工程版本的校验和运行检查才会 `completed`。
同一项目的多次运行按队列执行，不同项目及同一次运行中无依赖的任务可以并发。
运行和任务状态更新时，非 `agent.delta` 事件追加写入 `runs/{rid}.events.jsonl`（每行一个事件），运行快照 `runs/{rid}.json` 不再内嵌事件；`GET /api/runs/{rid}` 返回日志中最近 500 条，列表接口与状态检查不读取日志。读取时逐行容错：进程在写一行的中途退出时只丢弃这半行，追加前若文件不以换行结尾会先补换行，之后的事件不受影响。重启后导入历史并推进序号；旧版运行没有事件时不补造历史。没有 `runtime_version` 的遗留 queued/planning/running 运行仍置为 incomplete，运行中任务置为 incomplete，等待任务置为 skipped，记录 service_restarted。

新运行保存版本化 JSONL 会话日志。服务关闭时进入 `interrupted`，`finished_at=null`。启动后自动恢复符合条件且没有未确认副作用的新格式运行。用户主动暂停或服务商连接中断后等待手动继续，预算暂停后等待调整预算。已完成任务及已确认结果的工具不重放。工具结果未知、等待调用授权或提问时保留 `pending_calls`，`reason` 分别为 `uncertain`、`approval`、`question`，参数完整展示以供核对。`resume` 在非预算暂停时可先传 `{}` 获取待核对状态，也可以提交其中一部分或全部决策：结果未知时 `retry` 表示确认未执行、允许重试，`skip` 表示不重放并向模型报告结果未确认；等待授权时 `retry` 只允许这一次操作，`skip` 表示拒绝，该调用不会执行。单次许可绑定当前工具、参数和连接配置，连接变化后须重新确认。对 `ask_user` 使用 `answer` 并带 `value`，答案会作为工具结果返回，`skip` 则让专家基于现有信息继续。仍有运行级待核对项时返回 interrupted。`scope="task"` 的提问记录在对应任务的 `waiting_calls` 中，独立分支可继续执行。运行中可用同一接口逐题提交 `answer` 或 `skip`，所有可执行分支结束后仍有问题时，运行以 `pause_reason="task_questions"` 等待恢复。超时仍记录 `tool.completed`；其中 `uncertain=true` 的调用不会被视为已确认成功。记录损坏/版本不兼容返回 interrupted 和 `recovery_error`，不能从头重放。未知运行返回 404，运行中提交非任务级回答、终态或决策过期返回 409，参数无效返回 422。`cancel` 可终止 interrupted 运行；用户取消后不能恢复。运行锁冲突返回 409，不改写另一核心的快照。

工作台首次连接时在申请 WebSocket 票据的路径中加入 `replay=true`。服务端先发送 `connection.ready`，包含核心实例标识 `instance`、事件序号 `cursor` 和快照刷新原因 `refresh`。短暂断线后，客户端用同一项目、实例和最后已处理的序号（`after`）申请新票据。服务端按序补发该项目错过的运行、审批状态、资产和流式文本事件，随后继续推送实时事件。补发期间再次断线也从最后收到的位置继续。

核心在内存保留最近 2000 个跨项目事件。首次连接、核心重启或游标超出窗口时，`refresh` 分别为 `initial`、`instance_changed` 或 `cursor_expired`，工作台读取一次快照。成功增量重连时 `refresh` 为空。实时订阅队列溢出仍发送 `connection.resync`。握手和溢出标记只用于传输，省略 `replay` 的客户端继续使用原实时协议。
详见 [专家团执行与验收](expert-runtime.md)。

`GET /api/ws?project={pid}`（省略 project 则接收全部）。服务器推送 JSON：

```ts
type Event = { seq: number; ts: string; project_id: string; run_id: string|null; task_id: string|null;
               agent: string|null; type: string; data: Record<string, any> };
```

| type | data |
|---|---|
| `run.status` | `{status, error?}` |
| `plan.created` | `{summary, tasks: Task[]}` |
| `task.status` | `{status, result?, error?, changes?}`；`changes` 是该任务触及的文件路径，按首次出现排序，最多 200 项 |
| `team.note` | `{task_id, role, kind: "decision"|"interface"|"issue"|"handoff", text, ts}` 专家写入团队笔记 |
| `agent.delta` | `{text}` 模型流式文本增量 |
| `agent.message` | `{text}` 一步结束时的完整助手消息 |
| `agent.retry` | `{attempt, max_retries, delay_seconds, reason?, kind?, reset?, purpose?}` 暂时故障重试；`kind=context_overflow` 表示压缩后的推理重试，`kind=stream` 表示输出中途断开后整段重新生成（`reset=true` 时界面丢弃该任务未完成的流式文本），`purpose=summary` 表示摘要请求的故障重试 |
| `agent.compacting` | `{phase: "summary"}` 正在生成历史交接摘要，不是任务完成消息 |
| `agent.compacted` | `{before_chars, after_chars, archived_messages, pruned_outputs, reference, stages, summary_mode, summary_error?}`；`stages` 包含 `prune/offload/summary`，`summary_mode` 为 `none/llm/fallback` |
| `agent.resumed` | `{step}`；已从持久检查点恢复，继续原步数 |
| `agent.budget` | `{message, remaining_steps}`；本阶段剩余步数提醒 |
| `agent.recovery` | `{message}` 连续相同工具错误后的纠错提示 |
| `tool.started` | `{call_id, tool, arguments}` |
| `tool.progress` | `{message, call_id?, tool?, percent?}` 长耗时工具的中间进度；`message` 最多 300 字，`percent` 为 0–100 |
| `tool.completed` | `{call_id, tool, ok, output, artifacts, usage, error_code, error_category, elapsed_ms, timed_out, uncertain}`（output 为截断后的字符串；旧记录可能没有新增字段） |
| `tool.cancelled` | `{call_id, tool, error_code: "CANCELLED", error_category: "cancelled", elapsed_ms, uncertain}`；取消继续向下传递，远端作业可能仍在执行 |
| `agent.steered` | `{ids, revision, max_steps}` 专家已读取这些补充要求 |
| `agent.model_call` | `{model, purpose, role, tier?, status, prompt_tokens, completion_tokens, cached_tokens?, cache_creation_tokens?, retries?, network_attempts?, prompt_fingerprints?, elapsed_ms, error_code?, pricing, source?, request_id?}` 一次逻辑模型调用结束。OpenAI 兼容传输记录实际 HTTP 尝试数，以及实际请求的模型、系统消息、工具定义各自的 SHA-256（`model`、`system`、`tools`）。工具内调用的 `source="tool"`，复用响应保留原请求身份。缺少尝试数字段时，次数未知 |
| `tool.output_saved` | `{tool, reference}` 完整工具输出已归档 |
| `asset.created` | `{asset: Asset}` |
| `project.updated` | `{project: Project}` 项目资料或用户文件保存后更新 |
| `file.updated` | `{path: string}` 用户保存工程文件后更新 |
| `log` | `{level, message}` |

客户端可发送 `{"type":"ping"}`，服务器回 `{"type":"pong"}`。

### 长任务运行配置

- `agent.inspect_run_status`：默认 `false`。新运行的原生主会话可通过只读工具 `inspect_run_status({})` 查看步数、上下文估算、用量、预算和计划计数；不是新的 HTTP 接口。[返回值与限制](expert-runtime.md#按需查询运行状态)。
- `agent.memory_hybrid`、`agent.memory_shadow`：独立布尔开关，默认均为 `false`，分别控制实际排序和旁路对照。开启影子时，运行和上下文预览可含 `memory_evaluation`；`GET /api/projects/{pid}/memories` 的 `memory_shadow` 返回 `samples`、`reordered`、`changed_set` 和 `correction_delta`。[排序与统计口径](workspace-runtime.md#混合排序与影子评测)。
- `agent.agent_goal_loop`：布尔实验开关，默认 `false`，按运行冻结。仅原生单智能体的完整 Web 游戏在硬门禁通过后发起无工具的 QA 请求（`purpose=goal_review`），最多两轮目标修复。任务 `diagnostics.goal_review` 携带 `status`、`evidence`、`gap`、`repairs`、`no_progress`、`stop_reason` 等适用字段。阻塞时 `termination_reason` 为 `goal_` 加原因，例如 `goal_missing_evidence`、`goal_needs_user_input`、`goal_no_progress`、`goal_repair_limit`。原有暂停、预算和工具熔断仍有效。[范围与证据规则](expert-runtime.md#单智能体独立目标验收)。
- `agent.deferred_mcp_tools`：实验开关，默认 `false`，按运行冻结，旧快照缺键时关闭。开启后原生模型通过 `mcp_list_tools(server_id, query, offset)` 查找扩展参数，下一轮才能调用已加载的服务与工具组合。独立于 `agent.on_demand_tools`，不改变 MCP Apps 确认流程。[工具发现与失效规则](expert-runtime.md#按需加载-mcp-工具参数)。
- `agent.task_continuity`：实验开关，默认 `false`，按运行冻结，旧快照缺键按关闭处理。为原生专家提供当前会话的 `history_search`、`history_read` 和 `task_note`，并在成功压缩后建立本地索引。`agent.compacted` 事件可含 `history_sources`（写入条数）或 `history_error`（索引失败类型）。[使用示例与范围](expert-runtime.md#任务历史检索与工作便签)。
- `agent.context_budget`：模型请求的字符预算（包括消息、工具参数和工具定义），默认 160000，范围 16000–2000000；不是 Token 数。
- `agent.tool_output_synopsis`：实验开关，新运行默认 `true`，随 `runtime_settings` 冻结；旧快照缺键按关闭处理。长工具输出归档及历史裁剪时，用本地规则提取日志位置、试玩失败项和文件结构，保留首尾与原文回读引用。关闭后使用原首尾策略，不影响 `agent.quality_report_preview`、原文授权、分页格式或模型预算。详见[长工具输出结构摘要](expert-runtime.md)。
- `agent.window_scaled_limits`：对照实验开关，默认 `false`。开启后，模型窗口已知时字符预算取 `agent.context_budget` 与「半个窗口、最多 20 万 Token，按每 Token 3 字符换算」中的较大者（128K 窗口为 192000，200K 为 300000，1M 为 600000），窗口未知或更小时不变；单条工具结果的字符上限在窗口不小于 20 万 Token 时为 24000，不小于 100 万 Token 时为 36000，其余仍为 12000，模型能力表的 `tool_output_tokens` 和窗口四分之一的 Token 上限照常生效。按 Token 计的窗口上限不变。开关随运行冻结在 `runtime_settings`。Web 基准支持 `--compare-agent-setting window_scaled_limits=true`。
- `agent.status_line`：对照实验开关，默认 `false`。开启后，原生运行时在每步最后一条工具结果末尾追加一行 `[运行状态] 第 N/M 步 | 上下文约 X / 窗口 Token | 本任务输入 A（缓存命中 P%）、输出 B / 单任务输出预算 | 整次运行预算 U / L | 已用 T / 上限 分钟`。窗口未知、服务商未上报缓存或未设运行预算时省略对应部分。只陈述事实，不带指令；只追加在尚未发送过的最新工具结果上，不改写更早的历史。Web 基准支持 `--compare-agent-setting status_line=true`。
- `agent.max_parallel_tools`：每任务独立读取工具的并行上限，默认 4，范围 1–16；修改工具仍按顺序执行。模型流式输出时，排在第一个修改工具之前的只读调用会提前开始执行（预热），数量同受此上限约束。预热结果只有在模型最终给出的工具名与参数和预热时完全一致时才采用，否则丢弃后按最终参数重新执行；预热期间 `read_file` 记下的文件版本先暂存，结果被采用后才生效，因此推理被补充要求打断、重试或参数改变时，不会被当成“已读取”而绕过修改前必须读取的检查。
- `llm.explicit_cache`：显式提示词缓存，默认 `false`。只对阿里云百炼上文档列出的千问模型（`qwen-plus`、`qwen-flash`、`qwen3.5/3.6/3.7-plus`、`qwen3.5–3.8-flash`、`qwen3.7/3.8-max`、`qwen3-coder-flash`、`qwen3-vl-plus` 及其日期快照）和 OpenRouter 的 `anthropic/*` 生效；同一服务托管的 DeepSeek、Kimi、GLM 等不受影响。开启后最多加 2 个 `cache_control: {type: "ephemeral"}` 断点：System 中角色说明与引擎指南这段稳定内容的末尾，以及多步循环中最后一条消息；只有 system + user 的一次性请求（摘要、路由）不在尾部写缓存。百炼的显式缓存与隐式缓存互斥，缓存写入、命中价格与有效期应按实际账户和模型的服务商约定确认，因此默认关闭；可在「用量与成本」对比开启前后的 `cached_tokens` 与 `cache_creation_tokens` 再决定。无论是否开启，System 中的内部分界标记 `<!-- ruojing:dynamic-context -->` 都会在发送前替换为空行。
- 原生协议的提示词缓存不受 `llm.explicit_cache` 控制：
  - `anthropic`（Messages API 没有隐式缓存）始终加 `cache_control` 断点，每个请求最多 4 个：System 稳定段末尾，以及多步循环中本次请求的末尾和前两次请求的末尾。只有 system + user 的一次性请求不在对话里写缓存；`thinking` 块不加断点。用量中的 `cache_read_input_tokens`、`cache_creation_input_tokens` 照常记入 `cached_tokens` 与 `cache_creation_tokens`。
  - `openai_responses` 在 Agent 会话内发送 `prompt_cache_key` 和同值的 `session_id` 请求头。取值是由项目、运行和会话标识派生的 UUID，同一会话各步相同；会话之外的请求（画布、连接测试等）和 Chat Completions 协议不发送。
- `agent.llm_compaction`：是否启用模型交接摘要，默认 `true`。廉价裁剪/归档仍不能满足预算时才调用当前模型，摘要用量计入任务 `usage`；关闭后仍可生成带原文引用的确定性记录。
- `agent.max_context_retries`：每次推理遇到明确上下文超限后，额外压缩并重试的上限，默认 3，范围 0–5。0 关闭提供方超限重试，不关闭采样前预算检查；每次重试必须缩小请求，不消耗 Agent 步数，不重放工具。
- `llm.reasoning_effort`：`auto`（默认）、`off`、`low`、`medium`、`high`、`max`。8888.name 的 `gpt-6.2-astra` 支持四档手动强度，关闭时发送 `none`。官方 `deepseek-flash` 的中档偏好映射为 `high`。自动策略与截断恢复见 `expert-runtime.md`。
- `agent.max_continuations`：有近期成功产出或成功返回的校验、运行、试玩时额外续跑次数，默认 1，范围 0–3；0 关闭，不覆盖质量档位上限。
- `agent.max_task_output_tokens`：单任务累计输出预算，默认 262144，范围 1024–2000000。
- `agent.max_task_seconds`：单任务运行时长预算，默认 1800 秒，范围 60–14400；模型请求受超时约束，工具在安全边界停止。
- `agent.max_run_tokens`：运行的输入加输出 Token 总预算，默认 0 表示关闭，最大 100000000。并发专家、摘要、视觉工具共享请求预留和持久账本。额度不足时以 `interrupted`、`pause_reason="run_token_budget"` 暂停，保留任务和检查点，重启不自动恢复。`Run.token_budget` 提供 `limit`、`used`、`reserved`、`remaining`、`exhausted`、`blocked`、`required`（待发请求最低预留）、`estimated_tokens`（含估算的请求总用量）及 `unknown_requests`。`used` 不包含尚在途的 `reserved`；结果未知或用量缺失按预留保守结算。服务端以 HTTP 4xx（408、429 除外）明确拒绝的请求释放预留、按 0 计入，不算 `unknown_requests`；对应的调用记录为 `status: "failed"`、`http_status`、输入输出均为 0，费用按 0 估算。输入估算及未报告的服务商内部重试可能导致实际账单超出额度，图片/3D 生成费用不属于此 Token 限额。
- `agent.budget_cost_weighted` 默认 `true`。新账本以默认模型一个未命中输入 Token 的单价为一单位，按请求模型的未命中输入、缓存命中输入、显式写入和输出价格计算 `used`。请求无价格、默认模型无正输入单价或币种不同，按原始 Token 扣。缓存用量未知时按未确认输入预留费用，不假定缓存命中。原始 Token 另设 `4 × max_run_tokens` 的准入上限。`token_budget` 记录 `reference_price`、`raw_used`、`raw_limit`、已知命中及未命中输入、未分类输入与输出。`budget.json` 保存创建时的规则和每次请求使用的价格，恢复时沿用账本。
- 有限预算的单智能体和团队运行默认分配 65% 制作、20% 验证、15% 修复。`agent.verification_reserve` 和 `agent.repair_reserve` 各在 0–0.5 之间。制作人规划与制作共享制作额度，体验官和 QA 请求使用验证额度，修复轮使用修复额度。制作超限只结束制作任务。单智能体可在原会话内切到只读验证，发现问题后进入修复并复验。各段用量见 `phase_used`。
  - 团队运行：制作或修复任务触及预留时以 `incomplete/build_budget` 结束并保留成果，运行不暂停；依赖它的验收任务照常执行，但该任务未完成，所以运行仍不算完整交付。
  - 单智能体运行：新版账本先只读验证，发现问题才进入修复并复验。旧版账本仍先修复再验证。交付判定只认最终版本证据。
  - 单智能体 Web A/B 任务：新版账本在本版四路报告已核实但交付未通过、由验证进入修复时，主模型修复请求可用部分闲置验证额度。继续保护的验证额度为 `min(尚未用掉的验证预留, 初始验证预留的一半向上取整)`。例如原预留 340,000、已用 30,000，则仍保护 170,000，最多释放 140,000。原始与计价上限分别计算，不更改总额度，也不转给制作、可选请求、团队或独立阶段。`diagnostics.budget_phases[].verified_repair` 记录触发修复的工程版本，账本相应请求仍记入 `repair`。
  - 准入时，同一会话上次请求已报告缓存命中的，本次输入的 90% 按缓存价格比例预估；回复到达后以服务商实际用量为准。
  - `token_budget.verification_reserve`、`repair_reserve` 给出预留的 Token 数，`phase_used` 给出三段各自的已用额度。
- `agent.max_session_resumes`：对照实验开关，默认 0，范围 0–3。团队/自动安排运行中，任务因步数用完以 `incomplete/max_steps` 结束、且上一段有新的写入或成功校验时，在原会话追加一轮初始步数（最多此次数），不进入重新规划；0 保持原行为。任务记录 `session_resumes`，运行的 `recovery.session_resumes` 累计次数。
- `agent.session_resume_escalate_model`：对照实验开关，默认 `false`。原生运行时中，制作任务因 `max_steps`、`model_length`、`missing_stop_tool`、`empty_response`、`missing_artifacts` 或 `context_limit` 未完成时，若已配置混合模式领导模型或 `llm.task_models.complex`（且任务未显式指定画布模型），则在原会话清除跨模型思考签名并原地切换更强模型继续；记录 `task.model_switches` 与 `recovery.session_model_switches`。
- `agent.directed_team_notes`：对照实验开关，默认 `false`。开启后，`post_note` 开放 `mention_task_ids` 与 `mention_roles` 参数；笔记记录单调 `seq` 与 `mentions`，目标任务在下一步边界自动收到定向笔记（事件 `agent.note_delivered`，回执保存在 `run.note_receipts`，检查点游标为 `note_seen`），等待后台任务的专家会被即时唤醒，不写入人工 `steering` 队列。
- `agent.staged_run_workspace`：对照实验开关，默认 `false`。开启后，非 Godot 工程在 `runtime/run-staging/<run_id>/game` 私有暂存副本中执行制作、校验、试玩与 DSL 网页构建回执；仅当整次运行验收通过且正式目录无外部改写时原子发布到正式目录并记录 `run.staged_publication`（随后清理副本），失败、中断或冲突时保留现存正式目录与 `run.staged_candidate`。
- `agent.auto_direct_web`：对照实验开关，默认 `false`。为 `true` 时，`mode=auto` 且制作方式为 `auto` 的 Web 运行跳过制作人规划，使用快速直出计划（网页工程师 → 试玩 → QA）；指定专家团、角色阶段及要求高保真/真实模型的需求不受影响。制作方式为 `html` 的 Web 自动安排原本就走快速直出。开关打开且工程已有文件时，直出任务要求局部修改。
- `agent.dsl_check_source_context` 默认 `false`。启用后，DSL 工程的 `dsl_check`、`engine_validate`、`engine_run`、`engine_export` 因定位到源码的 RJD 错误失败时，在 JSON 回执后附上可读的 `.rj` 或 `.rj.ts` 出错行上下各 3 行。文件登记为已读取，可直接 `edit_file`。源码版本必须与检查时一致。
- `agent.dsl_check_full_source` 默认 `false`，可单独启用。诊断先给出各文件的错误片段，余量足够时将短文件展开并标注“完整源码，共 N 行”。所有文件共用 3000 字符上限，标题、行号和文件名都计入，同时受工具回执剩余空间限制。文件过长时保留错误片段，检查后文件发生变化时编辑仍需重新读取。
- `agent.dsl_deduplicate_source` 默认 `false`。诊断已附源码且同批只读调用中的 `read_file` 已返回同一文件版本的相同行时，发给模型的诊断用简短行号引用替换重复部分。原始工具回放保留全文。未覆盖行、版本不同、回执截断或脱敏时保留原有可见内容。`task.diagnostics.source_chars_saved` 在发生替换时累计发给模型的工具文本净减少的字符数。
- `agent.dsl_headless_bots` 默认 `false`。启用后，DSL 的 `engine_run` 在浏览器冒烟通过后执行无头试玩，摘要写入 `details.bots`。直接调用 `play_game` 试玩默认 DSL 网页时也会在浏览器前预检，同一任务可复用同版本的结果。运行异常、非有限数值、结算后计分和重开失配（RJD5001、5002、5008、5009）返回 `DSL_BOTS_FAILED`。警告 RJD5003–5007 允许继续，`play_game` 报告在 `headless_bots` 中附带摘要和诊断。默认时间预算为 20 秒，工具故障会注明原因，冻结网页沿用只读验证。
- `run.budget` 事件携带上述预算字段及 `action=usage|paused|increased`；`usage` 更新还带运行 `usage`，不逐条添加活动提示。CLI：`ruojing resume <run_id> --max-run-tokens 200000`；MCP：`resume_run(run_id, max_run_tokens=200000)`。参数是用户选择的**新总上限**，不改变全局设置，也不隐含工具执行授权。
- `llm.max_retries`：尚未输出时暂时故障的额外请求次数，默认 3，范围 0–8；连接测试固定为 0。余额或额度耗尽（如 `insufficient_quota`、欠费）以 `quota_exceeded` 结束，不重试。
- `llm.max_stream_retries`：已开始输出后流中断、缺少结束标记或服务流错误时整段重新生成的次数，默认 2，范围 0–5，与上一项分开计数；连接测试与基准测试固定为 0。工具只在完整响应后执行，重新生成不会重放工具。

专家团运行新增 `notes: TeamNote[]` 和 `replans: {round, summary, replaced, tasks}[]`；被补救计划替代的任务带 `superseded: true`，不再计入交付。补救轮次的 `plan.created` 携带完整任务列表。

运行的 `runtime_settings` 保存启动时的 Agent 设置，包括摘要开关与上下文恢复上限。任务及 `task.status` 的 `diagnostics` 包含 `context_compactions`（完成的历史整理次数）、`model_retries`（暂时故障重试）、`peak_request_chars`（主推理峰值）、`context_overflow_retries`（超限恢复）、`summary_calls`（摘要尝试）、`summary_fallbacks`（启用模型摘要但回退到确定性记录的次数）、`resumptions`（从检查点恢复次数）。历史记录可能缺少新增字段。上下文恢复耗尽或没有可压缩空间时，以 `incomplete/context_limit` 结束；新增终止原因还包括 `incomplete_stream`、`invalid_stream`、`stream_error`、`quota_exceeded` 和 `repeated_tool_errors`。`nudges` 记录输出截断、内容审核拦截或未调用必需提交工具时追加纠正提示的次数。

### 工程文件工具

- `read_file` 记录文件内容摘要；`write_file` 覆盖、`edit_file`、`delete_file` 与 `patch_files` 的修改/删除都要求先读取，摘要与磁盘不一致时返回版本冲突。
- `edit_file` 精确查找替换失败时按整行宽松匹配（忽略行尾空白、缩进、常见 Unicode 标点差异，须唯一），保留 BOM 与逐行 CRLF/LF 行尾。
- `patch_files({files: [{action: "add"|"update"|"delete", path, content?, edits?}]})` 一次最多 20 个文件，同一文件只能出现一次。先完成全部校验与替换计算，任一项失败则所有文件都不修改；存储层在锁内再核对一次版本后逐个写入/删除，中途出错（如 Windows 上文件被其他程序占用）会把已写入的文件恢复为原内容、删除新建的文件，再把原错误返回给模型。回滚本身也失败时，错误信息会列出未能恢复的文件。
- 写入后附带轻量语法预检，结果以「（语法提醒：…）」附在工具输出中，不阻断保存：JSON（`tsconfig*.json`、`jsconfig*.json`、`.vscode/` 下的配置和 `.jsonc` 允许注释与尾逗号）、Python（AST）、JavaScript（找到 node 时用 `node --check`，`.js/.mjs` 按 ES 模块）、GDScript（缩进字符前后一致 + 括号配对）、C#（括号配对）。完整校验仍以引擎的 `validate` 为准。

所有专家额外获得只读工具 `read_tool_output({reference, offset?: 0, limit?: 4000})`。offset/limit 使用字符位置，返回 JSON `{reference, offset, total_chars, content, next_offset}`；`next_offset=null` 表示读完。只允许回读本任务获得的引用，不能读取其他任务的记录。原文保存在项目 `runtime/out_*.txt`，不计入游戏产出，不进入源码导出；随项目保留，不由缓存清理删除。新格式运行的检查点恢复会同时恢复引用授权，压缩后的会话可以继续回读原文。
