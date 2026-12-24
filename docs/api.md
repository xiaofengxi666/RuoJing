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
| POST | `/api/settings/model/test` | 用当前表单 `{base_url, api_key, model, protocol?, reasoning_effort?, role?}` 测试流式连接，返回 `{ok, latency_ms, model, notice?}`。`reasoning_effort` 默认 `auto`。改用最高强度或无法确认托管功能时，`notice` 会说明原因。协议可选 `openai`（Chat Completions，默认）、`openai_responses`、`anthropic`、`google`。`anthropic` 的服务地址末段不是版本号（如 `/v1`）时，对话与模型列表请求会自动补上 `/v1`，保存的地址不变 |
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
         protocol: "openai"|"openai_responses"|"anthropic"|"google";
         reasoning_effort: "auto"|"off"|"low"|"medium"|"high"|"max"|"ultra"|"persistent";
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
  agent: { max_steps: number; max_fix_rounds: number; max_replans: number; max_task_seconds: number };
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

## 首页创意对话

`POST /api/creation/discuss` 需要创作者鉴权。请求包含 `action: "chat" | "design" | "handoff"`，可传 `prompt`、`history: {question: string, answer: string}[]`、`mode` 与 `expert_roles`。返回一对 `{question, answer}`。无服务端会话，不接受项目 ID、团队 ID、任意系统指令、附件或工具字段，不读取项目、不启动运行。

- `chat` 需要 1–8000 字的 `prompt`。`design` 生成 Markdown 策划案，`handoff` 整理制作需求，均要求至少一轮历史且不能附带未发送的输入。
- `mode` 默认为 `agent`，不传专家。`expert` 要求 `expert_roles` 中有且只有一个专家 ID。`team` 和 `auto` 可选传参与角色列表，省略时按问题选择专业视角。未知、重复或制作人角色会返回 422。仅使用系统内置的公开角色名称，每个请求一次文本模型调用，不加载制作提示词或执行工具。
- 在前端显式引用 GameMind 时，先用只读项目概览生成可编辑摘要。只有用户发送的文字会进入对话接口。
- `history` 按时间顺序提供最近的完整问答，最多 12 轮，每段 1–8000 字。仅 `design` 与 `handoff` 可额外提供 `earlier_questions: string[]`，包含紧接这些问答之前的已发送用户发言，按时间顺序排列，至多 48 条、合计 8000 字。两部分历史总计最多 32000 字。
- 输入无效返回 422。模型调用失败、空白、截断、超长或带工具调用的答复返回 502。超时（120 秒）返回 504。客户端断开后取消本地等待及模型调用。
- 保存到现有项目需要用户另行确认，分别使用 `PUT /api/projects/{pid}/canvas`（便签及画布版本检查）和 `POST /api/knowledge`（指定 `project_id`、`status: "draft"`）。转制作返回的文字不是任务提交。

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
| POST | `/api/projects/{pid}/uploads` | 用户附件 `{name, data}`（`data` 为 base64，≤ 20 MB，支持图片 png/jpg/jpeg/webp/gif、视频 mp4/webm、模型 glb/vrm/obj/fbx、动作 vrma、音频 mp3/wav/ogg、Word 文档 docx 和文本 txt/md/json/csv，其他类型返回 415）→ `Asset`（`source: "upload"`），同时推送 `asset.created`。上传 PNG 特效图集时提供 `pixel_effect` 帧信息，可同时传 `request_id` |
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

## 游戏模板与试玩调参

[模板接口](game-templates.md#api)支持推荐、预览、复制、直接调参和外观切换。首页用 `POST /api/templates/creation-plan` 提交 `prompt` 和 `dimension`，得到 `templates` 和 `components`。组件条目包含 ID、名称、系列、版本及匹配理由，查询不会安装文件。只查模板可继续使用 `POST /api/templates/recommend`。

用 `GET /api/templates/{id}/preview` 获取冻结试玩网址，再用 `POST /api/templates/{id}/remix` 创建独立项目。保存到已有工程使用 `PUT /api/projects/{pid}/game-tuning`。参数判定的适用范围、冲突处理及撤销方法见[试玩调参与可解性数据](game-templates.md#试玩调参与可解性数据)。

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

### GameMind 智能中枢

`GET /api/projects/{pid}/game-mind` 使用创作端鉴权，返回只读[项目概览与开发建议](iteration-workflow.md#gamemind-智能中枢)。不启动原作、导出网页、调用模型或提交任务。读取期间工程或画布版本不一致返回 409。

- `revision`、`canvas_revision`、`stage`、`question`：工程和画布修订、中文阶段名和验证卡问题。
- `sections`：`design`、`files`、`assets`、`memory`、`history` 的数量及每类至多 3 个 `{id, label}` 样本。排除停用节点、DSL 导出物、全局记忆及停用、非活跃或待核对的项目记忆。关闭记忆后不读取记忆内容。
- 有对应资料时，`sections` 还会列出画布便签 `notes`、项目已发布知识 `knowledge` 和知识草稿 `drafts`。每类至多展示 3 个标题，不含正文、全局知识、已归档或其他项目的文档。便签不计入玩法节点，草稿不参与检索。
- `plans`：按本地规则排序，包含 `id`、标题、依据、建议分工 `steps`、验收条件 `check` 和可空的 `feedback_id`。来自本版反馈的迭代草稿仍通过 `/iterations/{id}/draft` 校验。停止决定只返回 `rethink` 提案。
- `browser_ready`、`browser_note`、`warnings`：只检查 Web 根入口或 DSL 本版网页构建记录，不保证存在可复验路线、游戏能运行或验证已通过。设计工具不依赖此标记。

专家可显式调用 `read_project(game_mind=true)` 读取阶段、启用的设计节点摘要和首选建议，不返回概览中的记忆样本。运行期间使用本轮冻结的画布和创作范围，仅关联本轮指定的反馈。普通 `read_project()` 不加载这些额外信息。

### GameMind 资产与实测

创作端调用 `GET /api/projects/{pid}/game-mind/assets?expected_revision={revision}&fps=60`。必填的 `expected_revision` 来自项目概览，格式为 64 位小写十六进制。可选整数 `fps` 范围是 1 至 240。缺省时不给出帧率达标结论。参数非法返回 422。项目忙碌、版本冲突或读取中画布和体验锁发生变化时返回 409。客户端同时核对响应的 `canvas_revision` 与概览快照。

返回 `MindAssetGraph`，包含 `revision`、`canvas_revision`、`assets`、`animations`、`routes`、`goal`、`human` 和 `warnings`。

- `assets` 包含工程相对路径、类型、字节数、SHA-256、导入关系、素材槽、源码候选位置、外部依赖、片段和静态预算。最多 128 项，优先交付清单和已导入模型。只展开单个至多 64 MiB、累计至多 128 MiB 的 GLB。路径引用最多扫描 200 个文件，单文件 512,000 字节，总计 2,000,000 字节。动态路径可能遗漏，不发起外部访问。
- `animations` 记录画布状态和输入或字段触发条件。`source_id` 指向画布连接的模型或精灵图，`asset_id` 指向可选的独立动作。GLB 声明可在单个 `animations[]` 片段的 `extras` 中加入 `{"events":[{"event":"lift","time_ms":250}]}`。时间从片段起点计，每片段最多 64 个标记。
- `routes` 最多返回 12 条本版路线。来源有 `recorded`、`regression`、`delivery` 和 `goal`。步骤 `step=0` 为初始画面，操作从 1 开始，包含等待。原报告的 `step_index` 从 -1 开始。帧的 `elapsed_ms` 从路线开始计。截图和时序帧包含原件 URL 与摘要，按创作端资源授权方式读取。分次采集的画面用 `split_capture` 标明。音频仅列采集到的总线峰值。
- `performance` 按 `route`、`peak`、`peak_replay` 区分采样。有效样本至少有 60 个帧间隔。P95 与 `1000 / fps` 均按一位小数比较，最长任务必须小于 200 ms。预算状态为 `within`、`over` 或 `unmeasured`。仅当原始录制可复核且场景、环境和采样条件一致时，`comparison.p95_delta_ms` 才给出本次减原始录制的差值。此接口不改变 QA 门禁。

下例是游戏在第一步派发事件后由 `window.__ruojingInspect()` 返回的状态片段。初始状态给出 `event_seq: 0` 和空数组。保留最近至多 32 条连续编号的事件，编号与游戏实际派发顺序一致。

```json
{
  "event_seq": 1,
  "events": [
    {"seq": 1, "event": "lift", "target": "kite.glb", "clip": "Rise", "time_ms": 250}
  ]
}
```

事件序号不连续时不推断新增事件。使用[协作式模型加载器](asset-delivery-contracts.md)后，同一步已观测到挂载且绘制过、摘要与工程文件一致的模型，且片段名唯一时，才核对事件名和片段毫秒时刻。标记状态分别为 `matched`、`mismatch`、`unlinked`。标记一致仅说明声明和游戏上报值吻合，实际表现仍需检查画面。

### Web 多参数联合推演

`POST /api/projects/{pid}/game-mind/forecast` 使用创作端鉴权，输入为本版工程、画布和 1–24 个配表 ID。每项接受单个数值或有序闭区间，两端均要符合配表范围和步长，至少一个参数发生变化。

```json
{
  "expected_revision": "<工程的 64 位摘要>",
  "expected_canvas_revision": null,
  "values": {"jump_speed": [450, 500], "gravity": 800}
}
```

返回 `proposed` 将单值规范为相同上下界。最多返回 80 个表达式 `rows`，每项提供脚本行列、参数、读取和计算位置 `hops`、规则与状态字段。比较的 `status` 为 `changed`、`possible`、`unchanged` 或 `unknown`，分别表示按配表代入后真假确定变化、区间可能跨越、区间未见跨越、信息不足。`before`、`after` 为布尔或 `null`。非比较的直接赋值看 `before_range`、`after_range`，不可估算的范围为 `null`。区间按连续包围计算，重复变量和离散步长可能使估计偏宽。没有执行游戏，不能据此认定实际进入分支。

`design`、`checks` 和 `warnings` 分别列出画布关联、建议复测的体验锁及限制。只有确定翻转且匹配字段才标记 `threshold_changed`。缺少静态分析器时仍返回警告和可核对的画布信息。请求结构不合法返回 422。工程忙、工程或画布失效、参数非法、分析期间基线变化等返回 409。此接口不生成审批用的 `snapshot`，不写入配表或创建任务。

### Web 调参影响预查与计划确认

创作端向 `POST /api/projects/{pid}/game-mind/impact` 提交以下四个字段。两个版本取自同一次 GameMind 概览或世界模型。没有设计画布时显式传 `null`。参数 ID 和范围来自 `GET /api/projects/{pid}/game-tuning`。

```json
{
  "expected_revision": "<工程的 64 位摘要>",
  "expected_canvas_revision": null,
  "parameter": "jump_speed",
  "value": 500
}
```

- 服务端读取原值，校验范围和步长，返回 `parameter`、`proposed`、`revision`、`canvas_revision` 和输入摘要 `snapshot`。摘要覆盖项目、分析器版本、拟改参数、工程与画布版本、完整回归要求和显式关联的有效作者决定。
- `reads` 提供文件、从 1 开始的行和 UTF-16 列、可追踪规则与导出字段。仅直接数值比较提供 `comparison`。`design` 列出画布绑定和下游。`checks` 按状态路径匹配体验锁，含基线 ID、修订、设备、种子、步骤、操作摘要、时长、期望及 `threshold_changed`。`baseline_count` 是全部路线数。`decisions` 最多返回最近六条。`warnings` 说明动态访问、截断或分析不可用等情况。
- 预查不运行用户代码、调用模型、创建任务或写回工程。输入结构不合法返回 422。工程忙、版本不一致、配表不合规或基线无法读取时返回 409。没有静态匹配时仍须按原验收要求复测。

| 环节 | 请求与响应 |
| --- | --- |
| 提交评审 | `POST /api/projects/{pid}/runs` 使用 `mode="team"`、`review_plan=true`、`goal_mode=false`，`tuning_review` 取上面四个字段加原样返回的 `snapshot`。单独提交，不与排队、试玩反馈绑定合用。服务端重新分析，不接受前端提供的依赖结论。 |
| 读取计划 | 在运行详情的 `plan_proposal` 或 `plan.proposed` 事件读取 `tuning_impact` 和 `review_hash`。摘要按阈值变化优先，最多列出 12 处读取和 12 个复测步骤。 |
| 批准或退回 | `POST /api/runs/{rid}/plan` 在原有 `action`、`answers`、`feedback` 外带上当前 `review_hash`。服务端核对运行、轮次、方案、报告及输入。退回后重新分析，旧轮次不能批准。输入发生变化返回 409，需取消旧计划后重新预查。普通计划沿用原协议。 |
| 冻结范围 | `plan_proposal.tuning_contract` 随审批返回，批准后保存在运行的 `tuning_contract`。其中 `digest` 覆盖目标值、全部配表、文件归属、任务依赖、可识别事件与规则接口、原始输入、回归要求及验收摘要。修改草稿文字不会替换目标值。 |
| 执行进度 | `GET /api/runs/{rid}` 中 `tuning_gate_id` 指向本轮集成任务。`tuning_checks[]` 记录轮次、状态、实际文件变化、责任角色、诊断与候选摘要。状态为 `passed`、`failed` 或 `unverified`。检查通过仍需完成最终验收。 |
| 证据与发布 | `baseline_results[基线ID].integration_id` 关联本轮集成。发布后 `tuning_publication` 保存工程版本、文件清单摘要、验收及接口契约摘要、运行 ID、版本 ID。`sync=pending` 表示正式版本已更新，恢复原运行以补写记录。`sync=completed` 表示已同步。 |

已关联的调参运行自动启用副本，禁用修改本轮范围的补充指令。可在计划卡退回修改。若要改参数、目标或体验锁，单独调整后重新预查。参见[集成、修复与发布流程](game-mind-architecture.md#第二阶段--把评审决定带到同一份候选上)。

### GameMind 创作实验

下表相对于 `/api/projects/{pid}`，均使用创作端鉴权。写入和实验请求携带当前工程的 `expected_revision`，保留新项目时它位于 `recipe` 内。版本冲突时刷新项目并重新试验。字段类型以 `/openapi.json` 及 [TypeScript 契约](../web/src/generated/creator-api.ts) 为准。[接入和验证示例](game-mind-studio.md)涵盖判定钩子、局内授权以及导出范围。

| 方法与路径 | 输入和返回 |
| --- | --- |
| `GET /mechanics` | 机制目录。含适用玩法、输入输出、所需状态、依赖、互斥和验证方法。 |
| `POST /mechanics/solve` | `MechanicRequest` 指定 `invent`、`compose` 或 `teach`。返回可试玩原型、各关演示链接、操作解、反例、触发前缀和淘汰计数。`fingerprint` 用于在当前工程保存原型。`gameplay_revision` 用于跨工程重算时比较规则文件、关卡和调参表的内容哈希，不含来源工程版本和临时 URL。 |
| `POST /mechanics/create` | 传回 `recipe`、`fingerprint` 与 `request_id`。服务端重新生成并核对，成功返回 201 和独立项目。相同请求可安全重试。 |
| `POST /mechanics/motion-example/preview` | `MotionExample` 可提供参数 `values`。返回独立预览、内容指纹和已校验的调参表，省略参数可预览原版。 |
| `POST /mechanics/motion-example/create` | 传回同一参数、`fingerprint` 和 `request_id`，保存为独立的《星环邮差》项目。 |
| `GET /player-twin` | 只读当前工程的授权统计和本版本最近六轮模拟。不返回样本编号、画面特征和探索路径图。 |
| `POST /player-twin/calibrate` | `Calibration` 要求授权、UUID v4、按键或分区频数、五档按住和间隔计数、重复次数。整段合计 1 至 512 次操作，相邻间隔总数比操作数少一。可选 `action_holds` 按动作分别统计按住时长（80、150、300、500、800 毫秒）。行合计须等于各动作次数，列合计须与 `holds` 一致。相同录制编号只累计一次。 |
| `POST /player-twin/explore` | `TwinRequest` 指定策略、3 至 32 步及种子。每次一轮，客户端可连续请求。中断不完整轮次时不提交该轮结果。 |
| `POST /player-twin/clear` | 清除本项目的授权统计与模拟记录，返回空统计。 |
| `GET /adaptive-director` | 返回工程版本和已经安装的可识别策略。 |
| `POST /adaptive-director/preview` | `DirectorChange` 提供 `policy`，只创建独立预览。 |
| `PUT /adaptive-director` | 校验实时参数刻度和导演配置，在 Web 入口安装或更新脚本，保存版本历史。 |
| `POST /adaptive-director/remove` | 移除可核验的脚本和引用，保留手工更改的文件并报告冲突。 |
| `GET /design-experiments` | 查询版本、体验锁、已确认反馈、本项目笔记及明确共享的本地经验。 |
| `POST /design-experiments/compare` | `VersionTrial` 在两个版本复跑同一路线，返回截图、字段差异、断言结果及绑定项目和版本的 `ticket`。新对照替换上一份未保存的凭证。 |
| `POST /design-experiments` | `SaveExperiment` 保存笔记，可带对照凭证和反馈编号。默认私有，请求编号用于去重。 |
| `GET /design-experiments/{identity}/proof` | 仅本项目可以取回已保存且仍可核验的成对证据。 |
| `POST /design-experiments/edit` | 提交笔记 `id` 和最新 `updates`，执行 `share`、`private` 或 `remove`。 |
| `POST /documentary` | 返回 `DevelopmentFilm` 分镜、图片和诊断。制作请求、反馈、设计实验和重新拍摄由各自的选项控制。HTML 与 WebM 在前端导出。 |

轨迹测量和规则推演通过已有的冻结预览及受来源校验的窗口消息完成。保存轨迹参数沿用游戏调参接口。专家调用 `read_project(game_mind=true)` 时，相关设计经验按参考资料附带，作者判断、适用边界和反例应保留。跨项目共享仅在本机工作区生效。Web 工程的显式查询另提供 `optional_web_interfaces`，用于查阅可选的时钟、判定、坐标和导演接口，实际支持情况由工程和复验确定。

### 游戏世界模型

`GET /api/projects/{pid}/world-model` 返回只读[玩法关系图](iteration-workflow.md#6-游戏世界模型)。所有引擎可查看设计关系，只有 Web / DSL 读取浏览器试玩、基线和探索记录。使用创作端鉴权；工程、画布或基线在读取期间发生变化返回 409。无记录时返回空集合和 `warnings`，不自动运行浏览器或生成内容。

| 字段 | 含义 |
| --- | --- |
| `revision`、`canvas_revision` | 工程内容摘要和独立的画布修订；无可用画布时后者为 `null` |
| `nodes` | `id`、`name`、`detail`、`canvas_id` 和 `kind`（`entity`、`level`、`rule`、`parameter`、`input`、`state`、`baseline`） |
| `action_stats` | 按操作节点 ID 汇总。每次输入只计一次 `attempt_count`。`outcome_counts` 记录各结果的次数，合计等于尝试次数。`no_op_count` 对应 `outcome_counts.no_op`，缺省频次为 0。`samples` 每类保留一个代表步骤，包含报告、步号、输入时长、结果类型和操作前上下文 |
| `action_stats[id].numeric_deltas` | 资源及断言数值按路径、变化量字符串、频次分组，例如 `{"hp":{"0":8,"-1":2}}`。只计前后都有可比数值的步骤，排除布尔值、未知结果和可识别的实体替换 |
| `links` | `source` → `target` 为节点 ID，`kind` 区分 `design`、`binding`、`observed`、`requirement`。实测 `count` 统计操作后该字段的变化次数。`samples` 按 `outcome_type` 各保留最多 4 条，含 `route`、从 1 开始的报告 `step`、`duration_ms`、`before`、`after` 和用于对照的操作前字段 `context` |
| `routes` | 按 `id` 查找样本的 `source`、场景名、设备、种子和 `report_url`。`diagnostic` 是普通试玩，`preview` 是时光机预演，`exploration` 是复现过的探索对照，均不能替代交付证据 |
| `routes[].observations` | 仅在有裁剪、集合摘要或读取错误时附加。`step=0` 指初始帧，之后按含等待的报告步号索引。`truncated` 与 `dropped_paths` 指明裁剪，`enemies.*` 表示列表按摘要展示，`$` 表示整份状态超出采集上限。`collections` 按路径给出数量、状态频次和最多三个最近目标的索引、距离及相对坐标。`error` 记录读取异常 |
| `lab` | 本版最近一次自主探索的 `LabResult`，没有记录、版本不匹配或原件无法核对时为 `null`。仅 `confirmed` 的起点与候选进入图谱，不混入时光机 `decision` |
| `native_available`、`native` | 前者表示原生 Godot 工程可请求观测，不保证本机已安装引擎。后者是最近可核对的本版原生逻辑观测，缺失时为 `null`。图中用 `godot:` 前缀和 `binding` 关联步骤及节点属性，不计入 `routes` 或 `action_stats` |
| `rule_differences` | 最多 4 条可核对的画布输入规则差异，每条含画布规则 ID `rule`、状态路径 `field`、报告 ID `route`、从 1 开始的 `step`、`before`、`expected` 和 `actual`。按规则保留首个差异，空列表不表示设计已验证 |
| `decision` | 最近可核对的时光机对照；`original` / `alternate` 为操作节点 ID，`fork_step` / `first_difference` 为从 1 开始的输入序号（不含等待），`outcomes` 为至多 6 个结尾状态差异。无可用对照时为 `null` |
| `warnings` | 缺少观测、来源失效、达到采样或图谱上限等提示。图谱最多 400 个节点、1000 条关系 |

**原生 Godot 逻辑观测**　`POST /api/projects/{pid}/world-model/godot` 只接收 `expected_revision`。服务端从该版本工程根目录读取 `ruojing-playtest.json`，每步由 `expect` 指定场景内节点、公开属性与标量期望值。1–64 步，按键可按住 1–180 帧，另可等待 0–300 帧。在临时副本中以固定 60 帧/秒运行。仅完整通过且前后节点实例相同的路线可记录。响应 `scope=native_logic`，附引擎版本、场景、版本与构建、路线、运行器、报告摘要，以及逐步动作、起止帧和属性前后值。读取时核对原件与本版，失效则不展示。无原生画面，不产生交付凭据。无程序、无合法路线或运行失败返回 400，工程冲突返回 409，请求额外参数返回 422。

**从试玩定位源码**　`POST /api/projects/{pid}/world-model/source` 接收 `expected_revision`、`route_id`、从 1 开始的 `step` 和已观测的 `field`。两次独立重放比较操作与原地等待，返回 `matched`、`also_idle` 或 `no_match`。Web 使用普通网页入口。DSL 要求有效的本版构建回执和 `export/web/index.html` 路线，诊断页只加载构建清单中的公开文件。`dsl=true` 时，候选函数、写入与引用保留生成位置，有源映射才附带 `author` 的工程相对路径与 1 基行列。私有映射文件不提供给页面。定时输入、重载、受控场景和不能核对的实体不做定位。改版或构建失效返回 409。

键盘、点击、触控和持续按键均计入尝试。纯等待和只读检查只更新比较起点。结果互斥，分为进入胜利 `win`、进入失败 `loss`、可见字段或实体等结构变化 `boundary`、其他变化 `changed`、未见变化 `no_op` 和无法判断 `unknown`。页面重载、缺少可对照的状态或读取出错归入 `unknown`。统计覆盖本次纳入的报告，独立复跑和预演可重复同一操作。不能直接推断真人胜率、命中率或因果关系。

`POST /api/projects/{pid}/playtests` 和智能体的 `play_game` 为普通试玩保存独立的诊断索引，最多保留最近 24 份符合条件的报告摘要。图谱按当前工程版本复核原件、截图和操作序列，优先保留已有来源，再按时间倒序补入最多 4 份 `diagnostic`，按报告 ID 去重，总数仍受 12 份起点报告的限制。诊断索引不作为验收或基线的证据来源。浏览图谱不会扫描未登记的报告，也不会自动复跑。

智能体工具 `read_project` 接受可选 `world_focus`（最长 256 字符）。`*` 取概览，节点 ID 精确查询，名称或路径可部分匹配。`world_model` 返回最多 4 个焦点和 14 条关系，含直接上游和最多 3 层下游。操作焦点附带统计和各类代表步骤。有裁剪时附带 `truncated`、裁剪步数和路径示例。查无匹配时提供可用 ID 示例。运行中的智能体使用本轮冻结的画布，可纳入当前任务已核实的 `play_game` 记录。查询不改变验收状态。

#### 规则推演的工程参数

创作端可对 Web 项目调用 `POST /api/projects/{pid}/world-model/rules`。请求只接受上一次世界模型给出的 `expected_revision` 和 `expected_canvas_revision`，无画布时后者显式传 `null`。读取前后核对版本，变化返回 409。接口只读配表和静态脚本，不执行游戏，不保存试算值，不产生验收证据。

响应包含 `revision`、`canvas_revision`、`sources` 和 `warnings`。来源仅为按名称和单位筛选的建议。缺少 Node.js 或 TypeScript 时仍可读取配表，脚本未解析或位置达到上限时查看警告。

| 来源字段 | 含义 |
| --- | --- |
| `slot` | 跳跃使用 `lift`、`gravity`、`vx`，战斗使用 `hp`、`power`、`armor`、`interval`、`delay`，资源使用 `stock`、`cost`、`uses`。 |
| `symbol`、`value`、`factor` | 参数 ID 或常量名、原始值和显示换算系数。秒换毫秒时乘 1000，其余为 1。源码比较和调参预查始终使用原单位。 |
| `tuning` | 对应的配表项，含允许范围和步长。静态读取的顶层数值常量为 `null`。 |
| `sites` | 每个来源最多 12 个声明或读取位置，含文件路径、从 1 开始的行列号。直接与数值字面量比较时，`comparison` 给出 `operator`、`limit` 和 `reversed`。后者为真表示字面量在左侧。 |

图表和[三类规则推演](iteration-workflow.md#用规则推演比较两组参数)在客户端按用户选择的假设计算。源码中识别出的条件和试玩报告中的状态变化分别展示。

#### 源码关联与条件分组

创作端对 Web 项目调用 `POST /api/projects/{pid}/world-model/bindings`，提交前次世界模型响应的 `expected_revision`、`expected_canvas_revision`（无画布传 `null`）和 `node_id`。支持 `state:`、`tuning:`、`key:`、`hold:`、`click:` 和 `touch:`。版本不符、节点不存在或分析过程中工程、画布、基线发生变化时返回 409。接口不执行游戏脚本，不启动浏览器，不把候选位置写成实测关系。

| 返回字段 | 含义 |
| --- | --- |
| `sites` | 最多 32 个静态位置。配置值为 `config`，参数读取为 `read`，状态导出和写入为 `expose` 与 `write`，输入判断为 `key`、`selector` 或仅能匹配事件类型的 `listener`。位置指向原文件，行列从 1 开始，列按 UTF-16 计数。`symbol` 提供可识别的所属函数或参数名。 |
| `sites[].fields`、`rules` | 参数读取可能影响的状态和规则。写入位置的 `fields` 列出右值、分支或提前返回条件涉及的可见字段。 |
| `comparable_count`、`unknown_count` | 仅查询状态时统计。遍历已核对的原始报告，含目标字段未变的输入。无法进行前后比较的输入单列。 |
| `transitions` | 按操作、设备、时长、字段原值和可读的操作前条件分组。阶段和关卡之外最多选 8 个代码读取字段。`missing` 标出未观测到的条件。`outcomes` 记录各结果次数和代表报告、步号。优先显示分叉和变化，最多 12 组。 |
| `contrast` | 可选复验建议。`first`、`second` 为分组的零基索引，`field` 是唯一不同的已知分组条件。代表步骤须同入口、同设备、同视口配置、同种子、同操作、同时长、同字段原值。两个分组分别只有一种结果且结局不同。 |
| `experiments` | 状态节点最多提供 8 个[自动边界对照方案](iteration-workflow.md#运行自动边界对照)。`id` 绑定版本、画布、源码位置、输入和原始观测。`field` 是要调整的数值，`control_value`、`test_value` 为两组输入前的值。`target` 为观察目标，`before`、`original` 为原报告中操作前后的值。`result` 为最近一次可核对的诊断或 `null`。 |
| `warnings` | 包含解析环境缺失、源码范围超限、动态读取和分组分叉等提示。没有静态位置时仍可查看已观测的状态转移。 |

精确节点查询 `read_project(world_focus="state:phase")` 在 `world_model.bindings` 返回按任务读取权限过滤的摘要，最多列出 6 个位置、3 个分组及每组 3 种结果。若有建议复验，摘要优先返回对应的两组。普通查询、概览和非 Web 引擎保持原有读取范围。

#### 自动边界对照

创作端调用 `POST /api/projects/{pid}/world-model/experiment`。请求体沿用 `/world-model/bindings` 的三个字段，另传 `plan_id`，取自该节点的 `experiments[].id`。可选布尔值 `compare_idle` 默认为 `false`。服务端重新核对当前版本并生成方案。请求不能指定脚本、变量值、操作步骤或结论。查询绑定、刷新图谱和读取诊断不会启动游戏。

方案的 `condition` 使用公开字段名。若阈值来自另一个公开字段，`limit_field`、`limit_value` 给出该字段和本步实测值，干预只改左侧数值。字面量条件的这两个字段为 `null`。`path`、`line`、`column` 定位入口比较。能唯一关联到 `src/rules.js` 的同一动作和比较时，方案的 `rule` 另给 `action` 和该处的文件、行、列，否则为 `null`。静态位置不能证明执行。

每个方案在临时 Web 副本中执行四次操作对照。返回的 `control` 和 `variant` 各有两条记录，含目标值 `after`、入口比较计数 `true_count` 和 `false_count`、完整公开状态摘要 `state_sha`。每条记录的 `rule` 独立给出规则比较的同名计数，两个零表示该处未执行，`null` 表示没有匹配位置。诊断中保留 `plan_id` 和 `created_at`，按下表解释操作组的 `status`。

| 状态 | 含义 |
| --- | --- |
| `changed` | 同组两次结果一致，条件在两组间稳定翻转，目标值不同。 |
| `same` | 条件稳定翻转，目标值相同。 |
| `not_reached` | 至少一组没有执行该比较。 |
| `not_crossed` | 两组判定相同，或一次输入期间同时出现真和假。 |
| `unstable` | 同组重复执行的完整状态或判定计数不一致。 |

`compare_idle=true` 时另用四页，以等请求时长的等待替代最后一次操作，保留前序步骤。返回的 `idle.before` 是操作前的目标值，`idle.control` 和 `idle.variant` 各有两条同结构记录。未请求时 `idle` 为 `null`。下表按优先级说明 `idle.status`。

| 状态 | 含义 |
| --- | --- |
| `unstable` | 操作或等待的任一组复跑不一致。 |
| `also_idle` | 至少一个条件值下，仅等待时目标也改变。 |
| `inconclusive` | 操作时未执行或未稳定翻转入口判断，或仅等待时也执行了入口或规则比较。 |
| `supported` | 入口判断翻转，操作后的目标不同，两组仅等待都保持原目标值。仅支持该输入窗口内的局部影响。 |
| `counterexample` | 入口判断翻转，操作后的目标相同，两组仅等待都保持原目标值。 |

工程或画布变化、方案失效、项目忙时返回 409。回放受阻、环境或实际输入不符、操作前状态偏移、其他公开字段随干预改变、动态比较的操作数漂移、原值操作组未复现原结果等情况返回 400，不写入本次结果。项目独立保存最近 16 个方案的诊断，不纳入试玩报告、操作统计或验收。精确状态查询在 `world_model.bindings.boundary_experiments` 中最多提供两条稳定跨越边界的摘要，`control` 和 `variant` 均为 `[操作前条件值, 操作后目标值]`。摘要按可用情况附带阈值、规则计数和等待结论。[复核实例](studies/world-rule-evidence-20261222/README.md)另以专用脚本运行 QuickJS，通用对照接口只运行浏览器。

### 自主探索

`POST /api/projects/{pid}/play-lab` 使用创作端鉴权。请求 `{expected_revision, route_id?, hint_id?, goal?, budget?, ordering?, prefer_previous?}`，不接受调用方指定步骤、报告路径或结论。仅支持 Web 和已导出网页的 DSL。`route_id` 可取世界模型中非 `exploration` 的本版已核对路线。`hint_id` 只能取下方复测清单中的编号。两者互斥，均省略时按原策略从本版实测中选择，优先考虑失败局，提分时优先选有得分的记录。`budget` 为 3–6 的整数，默认 5，包含起点及预留的一次复跑。

#### 复测输入

- `GET /api/projects/{pid}/play-lab/hints` 返回 `{revision, can_trace, items}`。每项给出 `id`、`source`、`kind`、`source_revision`、`device`、`seed`、`steps`、`check_path` 和 `reason`。最多显示 6 项。`failed_check` 是本版普通试玩或正式回归首个可复核的状态断言差异，步号从 1 开始。`previous_inputs` 是上一份有登记的其他版本中通过且依赖完整的普通 Web 输入。只在改动局限于当时没有请求的局部文件时提示。新增、删除、改动已请求的文件、HTML、CSS、配表或无法核对导入来源均不推荐。
- `POST /api/projects/{pid}/playtests?trace_dependencies=true` 可为一次普通 Web 试玩采集依赖。默认关闭。需要固定种子、标准入口、非定时、无受控预设的短路线，排除录制、连拍、音频补测与允许阻止输入的操作。清单上限 1,024 个文件。返回摘要中的 `dependencies_complete` 表示采集是否完整，文件清单和实际请求保存在原始报告。开启 Chromium 脚本覆盖率可能影响时序，旧报告不能事后补采。
- `POST /api/projects/{pid}/play-lab/trace` 接收 `{expected_revision, route_id}`。创作者明确选择本版普通 Web 路线后，可另用一页重放输入并记录依赖。移除原断言，无种子时使用 123。返回 `{seed, dependencies_complete, report_url}`。只发起普通诊断，不直接修改基线或交付状态。
- 选取 `hint_id` 后，服务端持有工程运行锁，再次核对版本、工作区、登记来源、回执、报告、截图、输入和回归基线修订。无法复核时返回 409，不会自动改选其他路线。本版第一页只执行输入，失败前缀截止于该步，移除原断言和标签。起点不完整即停止。本局实测独立判断胜负，旧结果不参与判断。

#### 候选顺序

`ordering` 默认 `off`，保持原策略。`shadow` 只记录建议。`rank` 可调整下一页的候选。精确拼接优先，每次最多比较 6 个去重候选。专用规则按真实配置和已观测的起点路线校准，关键字段不一致、输入不支持或超时则沿用原顺序。其他工程可使用本版同条件的一步观测，按完整状态和动作匹配，提分或获胜需要至少两份不同报告支持。只有在本版起点启用排序且显式传入 `prefer_previous=true` 时，才允许在观测不足且无冲突时优先试同环境、相同完整操作序列的历史输入。

`LabResult.ordering` 和 `decisions` 记录模式及各页的候选数量、建议序号（从 1 开始）、操作摘要、是否换序、依据、样本与分歧。专用适配器另给映射版本、逻辑步频和种子、规则及适用时的配表摘要。预测只决定先试哪条路线，不能写入通过状态、生成证据编号或取代最后一页独立复跑。关闭排序即可恢复默认行为。

#### 探索目标与复跑

- `auto`（默认）：按当前起点和世界模型选择 `win`、`score` 或 `explore`。
- `win` 要求本局明确获胜。优先核对 `phase` 和 `status`。处于 `playing`、`paused`、`ready` 等非结算阶段时，忽略上一局残留的胜负。支持直接的 `phase="won"`、分开的 `phase="over", result="win"` 和只有 `result="win"` 的状态。也识别 `outcome`、`screen`、`mode` 和 `state` 中的结局标签。明确的相反胜负视为未知。
- `score`：比较 `score`、`points`、`coins`、`collected`、`fish`、`stars`、`progress` 中首个数值字段的终值。失败局不算提分；若起点获胜则候选也需获胜。
- `explore` 相对于本次重放的起点路线计算新状态。探索复跑和历史路径拼接按原始 JSON 比较，保留空值、空容器、类型和集合尾部。默认忽略顶层 `time`、`events` 和 `event_seq`，对这些字段的断言只保留明确指定的路径。

返回 `LabResult`：`revision`、`source_name`、`device`、`seed`、实际 `goal`、`metric`、`budget`、`status`、`best_index`、`detail`、`suggestion`、`trials`。`trials[0]` 是本次重放的参照；`best_index` 是从 0 开始的候选索引或 `null`。每页提供 `id`、`report_url`、`frame_url`、`actions`、`change`、`phase`、`score`、`new_states`、`discovery`、`signals`、`problem`。`confirmed` 表示独立复跑逐步一致，`unstable` 表示无法可靠对比或复现，`not_found` 表示未找到达标候选，`already_won` 表示寻路起点已获胜。无法选取起点、缺少观测或分数时返回 400；项目被占用或工程变化返回 409。

`POST /api/projects/{pid}/play-lab/pin` 接收 `{expected_revision, evidence_id}`，编号必须为本版最近一次 `confirmed` 获胜或提分结果的 `trials[best_index].id`。复核报告和截图，重新独立试玩验证终态等值断言，成功返回 201 和 `{item, verification, scenario}`。不覆盖已有基线。预演原件为 `choice_preview`，带 `preview_source=play_lab`，不作为交付证据。只读 `read_project(world_focus="*")` 的 `world_model.exploration` 可提供探索摘要与复跑编号，不会启动浏览器。

自动获胜锁的 `expect.win_guard` 在同一次观测上核对本局胜负和结算阶段。例如 `{"area":"ending","path":"result","value":"win","win_guard":{"phase":"over"}}` 要求阶段和结果同时相符。空对象仍要求当局获胜。缺省或 `null` 沿用普通断言的语义。已保存的手工断言不会被改写。回归记录中的 `observed_guard` 和 `observed_phase` 分别列出实际阶段字段与解析后的标签。

离线工具 `rehearse_route` 对无目标、未映射的输入和无法完整评估的样本返回 `verdict="abstain"`、`pass_rate=null`。查看 `sample_counts` 中的 `evaluated`、`passed`、`failed`、`no_goal`、`unmapped` 和 `unmodeled` 可以区分原因。中位时序样本无法评估时 `median_passed` 为 `null`。时长扫描的 `sweep.abstained` 记录弃权组合数，这些组合不进入 `stable` 和 `best`。排练结果不能替代浏览器证据。

### 自进化：参数对照

创作者接口，仅面向带 `tuning.json` 的 Web 游戏。与自主探索不同，参数对照固定输入，改变隔离副本里一个数值参数。每次最多 7 个独立浏览器页面，预演均带 `evidence_scope=choice_preview`、`preview_source=evolution`、基础工程版本与实际参数文件摘要，不进入当前工程的实测关系或交付证据。

| 方法 | 接口 | 输入与结果 |
| --- | --- | --- |
| POST | `/api/projects/{pid}/evolution` | `{expected_revision, route_id?, parameter_id?, goal?}`，`route_id` 为本版世界模型中的 `pt_…`，`parameter_id` 为已有参数 ID；省略或传 `null` 自动选取。`goal` 为 `auto`（默认）、`win` 或 `score`。不接受自定义文件路径、参数值或操作脚本。 |
| GET | `/api/projects/{pid}/evolution` | 本版最近一次的 `EvolutionResult`；没有记录或工程内容不匹配返回 `null`。复核报告、原始截图及逐页试验计划，不运行浏览器。 |
| POST | `/api/projects/{pid}/evolution/apply` | `{expected_revision, evidence_id}`，仅接受最近一次 `confirmed` 的 `trials[best_index].id`。在同一项目锁内复核、按实测字节保存并记录调参版本。返回 `{current_revision, parameters, can_undo}`。 |
| POST | `/api/projects/{pid}/game-tuning/undo` | `{expected_revision}` 使用采用后返回的工程版本，恢复前一份参数文件的原始字节。 |

`EvolutionResult` 含 `parameter`、选参理由 `rationale`、目标 `goal`、比较字段 `metric`、固定操作 `actions`、额外复测的 `guard_name` 和逐页 `trials`。每页提供编号、角色、值、结尾状态、得分、排除原因及报告和截图地址。`best_index` 从 0 开始，可能是未通过复跑的初选项；只有 `status=confirmed` 可以采用。`not_found` 表示本轮没有改善，`unstable` 表示回放条件或结果无法确认，`regression` 表示丢失额外胜局。项目被占用、版本冲突、报告损坏或采用不符合条件返回 409；没有合适起点或无法确认原版加载参数返回 400。

`read_project(world_focus="*")` 或指定本次 `tuning:<参数 ID>` 时，`world_model.evolution` 可返回复核后的副本摘要。它不触发试验，也不替创作者采用候选。

### 平行宇宙与参数融合

以下接口使用创作端鉴权，路径相对 `/api/projects/{pid}`。仅面向从 `index.html` 启动的可调参 Web 游戏。保存前须能核实参数文件加载、完整输入、状态或断言与页面稳定性。预演不会调用模型。参见[四组对照示例](iteration-workflow.md#11-平行宇宙与参数融合)。

| 方法 | 相对路径 | 输入与结果 |
| --- | --- | --- |
| POST | `/co-play/variants` | `{expected_revision, parameter_id}`。返回 `revision`、`parameter`、`guard_count`、`versions[]`。首项为原值，后续最多两个相邻可用值。每项的 `url` 仅供隔离预览。 |
| POST | `/co-play/adopt` | `{expected_revision, parameter_id, value, seed, width, height, events, path, observed}`。仅接受当前相邻候选。重放示范并用严格的字段值检查终点，再执行全部回归要求。通过后保存，返回 `{tuning, verified}`。 |
| POST | `/evolution/fusion` | `{expected_revision, left, right, route_id?, demo?}`。在独立页面对照原版 A、单改左项 B、单改右项 C、同时改动 D，返回 `FusionResult`。 |
| GET | `/evolution/fusion` | 从本版最近一次记录重建 `FusionResult`。没有记录或版本不同返回 `null`，不启动浏览器。 |
| POST | `/evolution/fusion/verify` | `{expected_revision, evidence_id}`。用 B、C 或 D 的 **初次报告编号** `trials[i].id` 选择复验对象，返回附带 `review` 的 `FusionResult`。 |
| POST | `/evolution/fusion/apply` | `{expected_revision, evidence_id}`。只接受最近一次通过复验的 **重放报告编号** `review.replay_id`。复核后按受测参数内容保存，返回 `{current_revision, parameters, can_undo}`。 |

`left`、`right` 各为 `{id, value}`。必须选两个不同的既有参数，数值符合各自范围、步长且不同于原值。输入路线必须二选一。

- `route_id` 为世界模型中当前版本的已核对报告编号 `pt_…`。沿用设备、视口、操作和种子，移除旧断言。
- `demo` 为 `{seed, width, height, events}`。现场试玩、时光机原路线及分支选段均可使用。种子为 0–4294967295 的整数，宽 320–1920、高 320–1200。只接受桌面 `key` 和 `click` 事件，使用录制事件的 `t`、`duration_ms`、`code`、`selector` 或 `x`、`y`，不得提交游戏状态或断言。单参数采用使用相同的输入字段，`path` 为只读状态路径，`observed` 为该字段的字符串、数值或布尔值。

四组对照每条路线最多 40 步、20 秒操作预算，包含录制间隙产生的等待。`FusionResult` 提供 `request`、`source_name`、`device`、`seed`、`actions`、`trials`、`guard_count` 和 `review`。每版的 `states`、`frames` 和 `first_difference` 以 0 表示初始状态，之后按操作和等待计步。截图只覆盖部分步骤。`problem` 非空时不可采用，包括观测不全、相对 A 没有状态变化或丢失胜局。

`trials[i].comparable` 仅表示该版与原版是否有完整可信的观测。相同结果或丢失胜局仍可比较，但不可采用。遇到输入不完整、页面重载、资源加载异常等情况时，需查看报告并重新对照。

有些内置模板提供按参数组合穷举得到的通关路线表。只有来源、规则文件和参数刻度均与该表匹配时，四组实验才检查 B、C、D 的可解性。若某个组合已证无解，完整的实测记录仍可查看，`problem` 会说明原因，`/verify` 返回 409。单条路线失败不会被推断为无解。可解性检查也不能替代对原有体验锁的复验。

`review.checks` 包含 A 和所选版的独立复跑，以及所选版对所有回归要求的检查。每项含 `name`、`device`、`problem` 和 `report_url`。两次复跑必须分别与初次对照的逐步状态一致。只有 `review.passed` 为真时才可确认采用。体验锁改变会使旧复验失效。版本冲突、报告或截图损坏、使用旧编号申请采用时返回 409。保存数值后可调用 `/game-tuning/undo` 撤销。需锁定体验时另用新版本号、示范输入与所选字段断言调用 `/playtest-baselines/record`，由服务端重新验证。

四组对照和复验报告带 `evidence_scope=choice_preview`、`preview_source=fusion`，不能用于交付验收。`read_project(world_focus="*")` 或查询本次任一 `tuning:<参数 ID>` 时，`world_model.fusion` 可返回已核对的参数、报告编号、首次差异、最多五个结尾变化字段及复验问题。该摘要不包含预览地址或完整操作序列。

### 创意导演

使用创作端鉴权。所有项目均可生成独立 Web 2D 原型，无需启动原工程、提供玩法参数文件或先导出 DSL 网页。预览与另存仍校验项目空闲、工程版本和创意指纹。

| 方法 | 路径 | 输入与结果 |
| --- | --- | --- |
| GET | `/api/projects/{pid}/creative-director` | `{revision, fingerprint, ideas, warnings}`。每个方向有 `id`、标题、机制验证卡 `brief`、玩法 `controls`、生成说明 `transfer` 和可空的 `cue`（线索类型、路线、从 1 开始的步骤和观测）。 |
| POST | `/api/projects/{pid}/creative-director/preview` | `{expected_revision, fingerprint, idea_id}`，`idea_id` 取 `rewind`、`switch` 或 `cargo`。返回 `{url}`，在独立游戏源临时提供冻结页面，不创建项目。 |
| POST | `/api/projects/{pid}/creative-director/create` | 在预览参数上增加 `request_id`。成功返回 201 和新项目，含 `director_source`、`creation_stage=prototype` 和 `validation_brief`。同一来源项目、同一请求编号重试返回已有原型，换方向复用编号返回 409。 |

指纹覆盖来源项目、工程和画布版本、采样路线编号、方向及生成内容。服务端复核本版原件，重新派生文件，不接受客户端传入的脚本、路径、关卡或结论。工程被占用、指纹不符或版本变化时禁止按旧卡片新建，返回 409。没有可用观测时 `cue=null`，只作为假设。`read_project(world_focus="*")` 的 `world_model.creative_hypotheses` 按需返回机制、问题和线索，不生成页面。预览不会产生原工程验收证据。

### 虚拟玩家群体

创作者接口。使用普通 Web 或已导出网页的 DSL 项目中已核对的短路线，发起[基于真实浏览器输入的策略对照](iteration-workflow.md#10-虚拟玩家群体)。不收集真人数据，也不接受客户端自报的脚本、策略结果或截图。

| 方法 | 路径 | 输入与结果 |
| --- | --- | --- |
| POST | `/api/projects/{pid}/player-cohort` | `{expected_revision, route_id?, rounds?}`。`route_id` 为本版世界模型中的 `pt_…`，省略或传 `null` 时优先通关路线。`rounds` 仅接受整数 `1`（默认）或 `2`。返回 `CohortResult`。 |
| GET | `/api/projects/{pid}/player-cohort` | 复核最近一组的报告摘要、截图原件、分组、设备、种子与操作计划，重算 `CohortResult`，不启动浏览器。不存在或版本不同返回 `null`；本版记录损坏返回 409。 |

每轮各自建立 `reference`，再派生至多四个不同的单步变体 `novice`、`explorer`、`cautious`、`bold`。保留设备和视口，每条路线最多 40 步、20 秒操作预算。首轮种子为空时取 `123`，第二轮种子加一并按 32 位无符号整数回绕。项目占用或版本变化返回 409，无可用路线或参照无法重放返回 400。

- `members`：逐局 `id`、角色、种子、`change`、`changed_step`、操作、状态、得分、`events`、结尾截图及报告地址。`outcome` 为 `won`、`lost`、`open`（窗口内未结束）或 `excluded`（见 `problem`）。`changed_step` 和 `events` 的步号从 1 开始，JSON 对象键为字符串。参照没有改动步骤。
- `curve`：每步实际到达 `reached`、失败 `lost`、通关 `won`、操作后未见字段变化 `idle`、重访旧状态 `loop`。不计参照、排除项及首次胜负后的步骤。`hotspot` 为优先检查的步号；无明显信号时为 `null`。`advice` 为建议，`warnings` 说明跳过的策略。
- 预演标记 `evidence_scope=choice_preview`、`preview_source=player_cohort`，不作为世界模型的新路线、回归基线或交付证据。`read_project(world_focus="*")` 可只读获取 `world_model.player_cohort` 的信号、样本编号和建议，不触发群测。

### 项目回归基线

| 方法 | 创作者接口 | 输入与结果 |
| --- | --- | --- |
| GET | `/api/projects/{pid}/playtest-baselines` | `{items, limit}`，列出当前项目保留的场景定义和来源，不返回历史通过结论 |
| POST | `/api/projects/{pid}/playtest-baselines` | `{version_id, evidence_id}`，从该版本的真实成功记录保留场景；重复保留相同定义返回已有基线 |
| PUT | `/api/projects/{pid}/playtest-baselines/{baseline_id}` | `{version_id, evidence_id, expected_revision}`，明确替换；修订冲突返回 409 |
| POST | `/api/projects/{pid}/playtest-branches` | `{expected_revision, events, fork_index, replacement, seed?, device?, width?, height?}`，在同一工程版本上只替换一次输入，返回 `original`、`alternate` 两条预演轨迹及 `status`、`first_difference`、`detail`、`revision`、`seed`，不写基线 |
| POST | `/api/projects/{pid}/playtest-baselines/record` | `{expected_revision, name, events, expect?, initial_state?, final_state?, seed?, device?, width?, height?}`，隔离重放并验证指定或推导的断言，通过才保存，返回 201 和 `{item, verification, scenario}`；替换时同时传 `replace_id`、`replace_expected_revision` |

从历史版本保留或替换基线的接口不接受调用者提供的步骤。录制和分支接口接受输入事件，`expected_revision` 为当前工程内容摘要，不是基线修订号。所有接口都不接受调用者声明的通过状态或报告文件路径。

[试玩时光机](iteration-workflow.md#5-试玩时光机与体验锁)的 `fork_index` 和 `first_difference` 都是从 0 开始的输入事件索引，不计系统插入的等待。`replacement` 沿用原操作的时间和时长；桌面使用 `key` 或 `click`，手机使用 `touch`。分支预演默认种子为 `123`，可选范围为 `0` 至 `4294967295`。每条轨迹包含 `before`、`steps` 和 `report_url`。`changed` 表示观察到差异，`matched` 表示所测字段或文字未见差异，`unverified` 表示无法可靠对照；没有可靠差异时索引为 `null`。预演报告标记为 `choice_preview`，不能用作交付结论。

新运行的 `project_baselines` 是提交时的快照；`baseline_results` 按基线 id 保存本次 `run_id`、基线修订 `baseline_revision`、工程 `revision`、`status`、`detail` 及实际生成的 `evidence_id/report_url`。两者随产出版本进入版本详情 `evidence`。适用范围见[按制作任务验收](task-acceptance.md#跨运行的项目回归基线)。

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
- `agent.auto_compact_token_limit` 控制大窗口模型的历史整理阈值，默认 320000 Token，可设为 0–2000000 的整数。已知窗口达到 200000 Token 时生效，实际阈值取设置值和扣除安全余量、预留输出后可用输入量的较小值。估算包含消息、工具参数、工具定义和图片。正常整理争取降至阈值的 80%，序列化请求另有 200 万字符保护上限。设置为 0 可切回字符预算。新运行冻结此值，缺少这个字段的历史运行继续沿用字符预算。
- `agent.context_budget` 为备用字符预算，默认 160000，范围 16000–2000000。小窗口、未知模型以及关闭 Token 阈值的运行使用它。旧配置自定义过字符预算时，升级后保留原限制。修改设置后启动新任务生效。
- `agent.tool_output_synopsis` 在新运行中默认 `true`，随 `runtime_settings` 冻结；旧快照缺键按关闭处理。长工具输出归档及历史裁剪时，用本地规则提取日志位置、试玩失败项和文件结构，保留首尾与原文回读引用。关闭后使用原首尾策略，不影响 `agent.quality_report_preview`、原文授权、分页格式或模型预算。详见[长工具输出结构摘要](expert-runtime.md)。
- `agent.window_scaled_limits` 是独立的实验开关，默认 `false`。开启后，20 万和 100 万 Token 以上的模型窗口分别将单条工具结果的字符上限从 12000 放宽到 24000 和 36000。模型能力表的 `tool_output_tokens` 和窗口四分之一的 Token 上限照常生效。仅在使用备用字符预算时，额外将字符预算放宽到半个已知窗口，按每 Token 3 字符换算，放宽值最高 60 万字符且不会降低手动设置值。开关随运行冻结在 `runtime_settings`。Web 基准支持 `--compare-agent-setting window_scaled_limits=true`。
- 原生 Web 单 Agent 制作时，已读索引最多保留 24 个文件的历史版本、读取范围、部分导出名和可识别的函数参数名。摘要和索引不授予修改权限。只有同路径、同版本、相同行内容仍在当前请求前文时，才会折叠重复页。连续 3 轮重复查阅时提示推进，连续每 5 轮把工程概览、目录列表、文件搜索与归档翻页暂停一轮，保留原有权限内的按行读取、修改和试玩。文件新版本、新行、工具失败或非查阅操作会重置连续计数。[离线回放与输入估算](studies/context-budget-20261224/README.md)
- 新建原创 2D Web 游戏时，原生单 Agent 的开工预读只登记 `index.html`、`style.css` 和 `src/main.js` 三个文件。默认制作指南提供内置库速查。用 `lookup_api(query="vendor")` 查看模块索引，传 `createSynthAudio`、`synth` 或 `vendor/ruojing-synth.js` 可单查用法。速查描述随软件提供的版本，不读取当前工程，也不授予写入权限。工程内的定制版本用 `read_file` 核对。完整冻结指南仍可用 `lookup_api(query="web")` 查阅。
- 首次原创 Web 创建在第一步因模型请求失败时，若没有产出或有效进展，且工程仍是原始脚手架，紧接着提交的合格创建任务可以恢复开工预读和创建保护。不会再次安装模板或组件。用户修改过工程后按已有工程处理。
- `agent.status_line`：对照实验开关，默认 `false`。开启后，原生运行时在每步最后一条工具结果末尾追加一行 `[运行状态] 第 N/M 步 | 上下文约 X / 窗口 Token | 本任务输入 A（缓存命中 P%）、输出 B / 单任务输出预算 | 整次运行预算 U / L | 已用 T / 上限 分钟`。窗口未知、服务商未上报缓存或未设运行预算时省略对应部分。只陈述事实，不带指令；只追加在尚未发送过的最新工具结果上，不改写更早的历史。Web 基准支持 `--compare-agent-setting status_line=true`。
- `agent.max_parallel_tools`：每任务独立读取工具的并行上限，默认 4，范围 1–16；修改工具仍按顺序执行。模型流式输出时，排在第一个修改工具之前的只读调用会提前开始执行（预热），数量同受此上限约束。预热结果只有在模型最终给出的工具名与参数和预热时完全一致时才采用，否则丢弃后按最终参数重新执行；预热期间 `read_file` 记下的文件版本先暂存，结果被采用后才生效，因此推理被补充要求打断、重试或参数改变时，不会被当成“已读取”而绕过修改前必须读取的检查。
- `llm.explicit_cache`：显式提示词缓存，默认 `false`。只对阿里云百炼上文档列出的千问模型（`qwen-plus`、`qwen-flash`、`qwen3.5/3.6/3.7-plus`、`qwen3.5–3.8-flash`、`qwen3.7/3.8-max`、`qwen3-coder-flash`、`qwen3-vl-plus` 及其日期快照）和 OpenRouter 的 `anthropic/*` 生效；同一服务托管的 DeepSeek、Kimi、GLM 等不受影响。开启后最多加 2 个 `cache_control: {type: "ephemeral"}` 断点：System 中角色说明与引擎指南这段稳定内容的末尾，以及多步循环中最后一条消息；只有 system + user 的一次性请求（摘要、路由）不在尾部写缓存。百炼的显式缓存与隐式缓存互斥，缓存写入、命中价格与有效期应按实际账户和模型的服务商约定确认，因此默认关闭；可在「用量与成本」对比开启前后的 `cached_tokens` 与 `cache_creation_tokens` 再决定。无论是否开启，System 中的内部分界标记 `<!-- ruojing:dynamic-context -->` 都会在发送前替换为空行。
- 原生协议的提示词缓存不受 `llm.explicit_cache` 控制：
  - `anthropic`（Messages API 没有隐式缓存）始终加 `cache_control` 断点，每个请求最多 4 个：System 稳定段末尾，以及多步循环中本次请求的末尾和前两次请求的末尾。只有 system + user 的一次性请求不在对话里写缓存；`thinking` 块不加断点。用量中的 `cache_read_input_tokens`、`cache_creation_input_tokens` 照常记入 `cached_tokens` 与 `cache_creation_tokens`。
  - `openai_responses` 在 Agent 会话内发送 `prompt_cache_key` 和同值的 `session_id` 请求头。取值是由项目、运行和会话标识派生的 UUID，同一会话各步相同；会话之外的请求（画布、连接测试等）和 Chat Completions 协议不发送。
- `agent.llm_compaction`：是否启用模型交接摘要，默认 `true`。廉价裁剪/归档仍不能满足预算时才调用当前模型，摘要用量计入任务 `usage`；关闭后仍可生成带原文引用的确定性记录。
- `agent.max_context_retries`：每次推理遇到明确上下文超限后，额外压缩并重试的上限，默认 3，范围 0–5。0 关闭提供方超限重试，不关闭采样前预算检查；每次重试必须缩小请求，不消耗 Agent 步数，不重放工具。
- `llm.reasoning_effort` 默认为 `auto`，也可选 `off`、`low`、`medium`、`high`、`max`、`ultra` 或 `persistent`。后两项要求 `protocol="openai_responses"`，服务主机为 `api.openai.com`、`8888.name` 或 `api.orange30.top`，且模型能力表允许工具和思考控制。
  - `ultra` 适用于 `gpt-6.3-astra`、`gpt-6.2-astra`、`gpt-6.2-sol`、`gpt-6.1-sol`，使用 `reasoning.effort="max"` 和 `multi_agent.enabled=true`。
  - `persistent` 仅适用于 `gpt-6.3-astra`，使用托管时钟和 `reasoning.experimental.persistent.deadline="24h"`，省略固定强度。两种模式均要求服务端支持对应的 Responses 测试版功能。
  - 使用 `https://api.orange30.top` 和 Responses 时，模型列表和对话会自动补上 `/v1`。两个中转服务拒绝相应的高级参数时，若境可用同一模型的 `max` 补发一次并提示。兼容请求不提供托管时钟或托管多智能体，不改已保存的偏好。测试连接会重新检测所选档位。
  - 显式保存不兼容的模式会报错。仅切换主模型、连接或能力声明时，若新配置不支持之前的模式，偏好恢复为 `auto`。专家或视觉模型临时改用不支持的连接时，仅该请求回到自动策略。
- `agent.max_continuations`：有近期成功产出或成功返回的校验、运行、试玩时额外续跑次数，默认 1，范围 0–3；0 关闭，不覆盖质量档位上限。
- `agent.max_task_output_tokens`：单任务累计输出预算，默认 262144，范围 1024–2000000。
- `agent.max_task_seconds` 控制单任务时长，默认 1800 秒，范围 60–86400。持续推理沿用此预算。模型请求受超时约束，工具在安全边界停止。
- `agent.max_run_tokens`：运行的输入加输出 Token 总预算，默认 0 表示关闭，最大 100000000。并发专家、摘要、视觉工具共享请求预留和持久账本。额度不足时以 `interrupted`、`pause_reason="run_token_budget"` 暂停，保留任务和检查点，重启不自动恢复。`Run.token_budget` 提供 `limit`、`used`、`reserved`、`remaining`、`exhausted`、`blocked`、`required`（待发请求最低预留）、`estimated_tokens`（含估算的请求总用量）及 `unknown_requests`。`used` 不包含尚在途的 `reserved`；结果未知或用量缺失按预留保守结算。服务端以 HTTP 4xx（408、429 除外）明确拒绝的请求释放预留、按 0 计入，不算 `unknown_requests`；对应的调用记录为 `status: "failed"`、`http_status`、输入输出均为 0，费用按 0 估算。输入估算及未报告的服务商内部重试可能导致实际账单超出额度，图片/3D 生成费用不属于此 Token 限额。
- `agent.budget_cost_weighted` 默认 `true`。新账本以默认模型一个未命中输入 Token 的单价为一单位，按请求模型的未命中输入、缓存命中输入、显式写入和输出价格计算 `used`。请求无价格、默认模型无正输入单价或币种不同，按原始 Token 扣。缓存用量未知时按未确认输入预留费用，不假定缓存命中。原始 Token 另设 `4 × max_run_tokens` 的准入上限。`token_budget` 记录 `reference_price`、`raw_used`、`raw_limit`、已知命中及未命中输入、未分类输入与输出。`budget.json` 保存创建时的规则和每次请求使用的价格，恢复时沿用账本。
- 有限预算的单智能体和团队运行默认分配 65% 制作、20% 验证、15% 修复。`agent.verification_reserve` 和 `agent.repair_reserve` 各在 0–0.5 之间。制作人规划与制作共享制作额度，体验官和 QA 请求使用验证额度，修复轮使用修复额度。制作超限只结束制作任务。单智能体可在原会话内切到只读验证，发现问题后进入修复并复验。各段用量见 `phase_used`。
  - 团队运行：制作或修复任务触及预留时以 `incomplete/build_budget` 结束并保留成果，运行不暂停；依赖它的验收任务照常执行，但该任务未完成，所以运行仍不算完整交付。
  - 单智能体运行：新版账本先只读验证，发现问题才进入修复并复验。旧版账本仍先修复再验证。交付判定只认最终版本证据。
  - Web 单智能体进入只读验证后，若正常验证额度不足，当前版本的工程检查、桌面和手机试玩均有通过证据，且修复尚未使用，则每次运行最多有一次 `review_playtest` 可使用部分闲置修复额度。仍保护初始修复预留的一半，向上取整，原始与计价额度分别计算。账本记录 `verified_review=true`，费用归入 `verify`。详见[评图预算条件](visual-review.md#单-agent-的评审预算)。
  - 单智能体 Web A/B 任务：新版账本在本版四路报告已核实但交付未通过、由验证进入修复时，主模型修复请求可用部分闲置验证额度。继续保护的验证额度为 `min(尚未用掉的验证预留, 初始验证预留的一半向上取整)`。例如原预留 340,000、已用 30,000，则仍保护 170,000，最多释放 140,000。原始与计价上限分别计算，不更改总额度，也不转给制作、可选请求、团队或独立阶段。`diagnostics.budget_phases[].verified_repair` 记录触发修复的工程版本，账本相应请求仍记入 `repair`。
  - 准入时，同一会话上次请求已报告缓存命中的，本次输入的 90% 按缓存价格比例预估；回复到达后以服务商实际用量为准。
  - `token_budget.verification_reserve`、`repair_reserve` 给出预留的 Token 数，`phase_used` 给出三段各自的已用额度。
- `agent.max_session_resumes`：对照实验开关，默认 0，范围 0–3。团队/自动安排运行中，任务因步数用完以 `incomplete/max_steps` 结束、且上一段有新的写入或成功校验时，在原会话追加一轮初始步数（最多此次数），不进入重新规划；0 保持原行为。任务记录 `session_resumes`，运行的 `recovery.session_resumes` 累计次数。
- `agent.session_resume_escalate_model`：对照实验开关，默认 `false`。原生运行时中，制作任务因 `max_steps`、`model_length`、`missing_stop_tool`、`empty_response`、`missing_artifacts` 或 `context_limit` 未完成时，若已配置混合模式领导模型或 `llm.task_models.complex`（且任务未显式指定画布模型），则在原会话清除跨模型思考签名并原地切换更强模型继续；记录 `task.model_switches` 与 `recovery.session_model_switches`。
- `agent.directed_team_notes`：对照实验开关，默认 `false`。开启后，`post_note` 开放 `mention_task_ids` 与 `mention_roles` 参数；笔记记录单调 `seq` 与 `mentions`，目标任务在下一步边界自动收到定向笔记（事件 `agent.note_delivered`，回执保存在 `run.note_receipts`，检查点游标为 `note_seen`），等待后台任务的专家会被即时唤醒，不写入人工 `steering` 队列。
- `agent.staged_run_workspace`：对照实验开关，默认 `false`。开启后，非 Godot 工程在 `runtime/run-staging/<run_id>/game` 私有暂存副本中执行制作、校验、试玩与 DSL 网页构建回执；仅当整次运行验收通过且正式目录无外部改写时原子发布到正式目录并记录 `run.staged_publication`（随后清理副本），失败、中断或冲突时保留现存正式目录与 `run.staged_candidate`。
- `agent.auto_direct_web`：对照实验开关，默认 `false`。为 `true` 时，`mode=auto` 且制作方式为 `auto` 的 Web 运行跳过制作人规划，使用快速直出计划（网页工程师 → 试玩 → QA）；指定专家团、角色阶段及要求高保真/真实模型的需求不受影响。制作方式为 `html` 的 Web 自动安排原本就走快速直出。开关打开且工程已有文件时，直出任务要求局部修改。
- 旧版 `agent` 设置中的 `dsl_check_source_context`、`dsl_check_full_source`、`dsl_deduplicate_source` 和 `dsl_headless_bots` 已移除。加载 `settings.json`、更新设置和导入备份时会忽略这四个键，下一次保存时清除。其他未知键仍按原规则校验。现行检查和试玩流程见 [DSL 项目工作流](dsl.md#项目工作流)。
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
