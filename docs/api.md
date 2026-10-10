# 若境 Core API 约定

Core 是一个本地 FastAPI 服务（默认 `http://127.0.0.1:8765`），前端（Electron 渲染进程 / 浏览器）通过 REST + WebSocket 与其通信。所有 JSON 字段均为 snake_case，时间为 ISO-8601 字符串。

## 基础

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/health` | `{ok: true, version}` |
| GET | `/api/settings` | 当前设置；密钥字段返回 `"***"`（未设置为 `""`） |
| PUT | `/api/settings` | 局部更新设置（深合并）；密钥字段传 `"***"` 表示保持不变 |
| GET | `/api/settings/defaults` | 默认设置副本，API Key 为空，不修改当前配置 |
| GET | `/api/settings/export` | 当前设置副本，递归省略 API Key，可用作局部配置备份 |
| GET | `/api/settings/models` | 从已保存模型服务的 `/models` 获取 `{models: string[]}`；密钥仅用于后端请求，不返回前端 |
| POST | `/api/settings/model/test` | 用当前表单 `{base_url, api_key, model}` 测试流式连接；返回 `{ok, latency_ms, model}`，不保存配置 |
| GET | `/api/roles` | 专家列表 `Role[]` |
| GET | `/api/engines` | 引擎列表 `Engine[]` |
| GET | `/api/providers` | `{image: ProviderInfo[], model3d: ProviderInfo[]}` |

```ts
type Role = { id: string; name: string; title: string; description: string; lane: string; tools: string[]; color: string };
type Engine = { id: "godot"|"web"|"cocos"|"unity"|"unreal"; name: string; dimensions: ("2d"|"3d")[]; available: boolean; detail: string };
type ProviderInfo = { id: string; name: string; configured: boolean; modes?: string[] };
```

### Settings 结构

```ts
type Settings = {
  llm: { base_url: string; api_key: string; model: string; vision_model: string; temperature: number; max_tokens: number };
  image: { default: "dashscope"|"openai"|"comfyui";
           dashscope: { api_key: string; model: string; base_url: string };
           openai: { api_key: string; base_url: string; model: string };
           comfyui: { base_url: string; checkpoint: string; workflow_path: string } };
  model3d: { default: "parametric"|"tripo"|"meshy"|"hunyuan3d_local";
             tripo: { api_key: string }; meshy: { api_key: string }; hunyuan3d_local: { base_url: string } };
  engines: { godot_path: string; blender_path: string; cocos_creator_path: string; unity_path: string; unreal_path: string;
             browser_path: string; node_path: string; godot_source: string; cocos_source: string };
  concurrency: { tasks: number; llm: number; image: number; model3d: number; blender: number; engine: number };
  agent: { max_steps: number; max_fix_rounds: number };
  creation: { engine: "web"|"godot"|"cocos"|"unity"|"unreal"; dimension: "2d"|"3d"; mode: "team"|"expert" };
  appearance: { theme: "light"|"dark"|"system"; reduce_motion: boolean };
  memory: { enabled: boolean; items: {id: string; text: string; enabled: boolean}[] };
};
```

配置在校验通过后原子写入；无效值返回 422，磁盘和运行中配置均保持原值。并发范围 1–16、步数 1–100、修复轮数 0–5；记忆最多 50 条，每条 500 字，不允许重复 ID 或重复正文。旧配置自动合并新增字段的默认值。

前端只提交实际变化的字段，避免调整温度或记忆总开关时覆盖其他窗口修改的模型与记忆列表。手动修改服务地址、应用服务商预设或导入不同服务地址时，会清空对应表单密钥。连接测试中的 `api_key: "***"` 只能用于已保存的同一服务地址（忽略末尾斜杠），不同地址返回 422，且不会发出模型请求。记忆列表本身仍按完整列表更新。

模型列表使用 OpenAI 兼容的 `{data: [{id: string}]}` 响应，过滤空 ID、非字符串和超过 200 字的 ID，去除首尾空白并按服务返回顺序去重。请求不运行模型、不修改配置；连接超时 3 秒，总超时 8 秒，不跟随重定向。`localhost` 和回环 IP 地址允许不配置 API Key。未配置或鉴权失败返回 400，地址无效返回 422，服务不支持、网络失败或返回格式不兼容返回 502，超时返回 504；错误仅含安全的中文 `detail`。前端始终保留当前模型，并允许手动填写模型名称，兼容未提供列表接口的服务。

## Skill 与知识库

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/skills` | 内置及自定义技能列表，含指令、启用状态与版本 |
| POST | `/api/skills` | 创建自定义技能，返回 201 |
| PUT | `/api/skills/{id}` | 更新自定义技能，须提供 `expected_version` |
| PATCH | `/api/skills/{id}` | `{enabled: boolean}` 启停技能，内置技能也支持 |
| DELETE | `/api/skills/{id}?version=N` | 删除自定义技能，内置技能不可删除 |
| GET | `/api/knowledge` | 知识列表，包含最近 20 次历史修订 |
| POST | `/api/knowledge` | 创建知识，返回 201 |
| PUT | `/api/knowledge/{id}` | 更新知识及状态，须提供 `expected_version` |
| DELETE | `/api/knowledge/{id}?version=N` | 删除知识与修订历史，运行快照保留 |
| POST | `/api/knowledge/{id}/restore` | `{version, expected_version}` 将历史修订恢复为新版本，返回完整 `Knowledge` |
| POST | `/api/context/preview` | `{prompt, project_id?: string|null}` 返回与新任务相同结构的上下文快照，不启动任务、不调用模型 |

```ts
type SkillFields = { name: string; description: string; instructions: string;
  roles: string[]; engines: string[]; enabled: boolean };
type Skill = SkillFields & { id: string; builtin: boolean; version: number; updated_at?: string };
type KnowledgeFields = { title: string; content: string; source: string; tags: string[];
  project_id: string|null; status: "draft"|"published"|"archived" };
type KnowledgeVersion = KnowledgeFields & { id: string; version: number; created_at: string; updated_at: string };
type Knowledge = KnowledgeVersion & { history: KnowledgeVersion[] };
```

每类自定义内容最多 100 条。Skill 指令最多 8000 字，`roles` / `engines` 为空时适用全部；知识正文最多 16000 字，标签最多 12 个。发布知识须填写来源；`project_id: null` 适用于全部项目，指定 ID 必须对应现有项目。编辑与删除的版本不匹配返回 409，未知内容返回 404。

检索预览使用已保存配置：未指定项目时采用默认创作引擎，仅检索全局文档；指定项目时也包含该项目已发布的文档。全局文档须与需求关键词相关，项目文档作为项目规范参与排序。预览结果包含 Skill、记忆、知识正文和节选标记；选择特定 Skill 的实际任务会进一步限制技能范围。恢复历史版本也验证原项目是否仍存在，已删除的项目范围须通过编辑重新选择，恢复不会改写旧任务快照。

运行新增 `context: {captured_at, skills, memories, knowledge, omitted_knowledge, omitted_skills}`：启动时按引擎和启用状态选取 Skill，按关键词匹配标题、标签和正文对已发布且适用的知识排序，最多引用 6 条、每条前 6000 字。每个专家的 Skill 指令预算为 24000 字。上下文随运行持久化，并传入制作人与专家提示词；不改变现有工具权限。后续知识或设置修改不影响已有快照。`knowledge` 快照不携带修订历史，节选条目标记 `truncated: true`。

## 专家团与扩展

| 方法 | 路径 | 说明 |
|---|---|---|
| GET / POST | `/api/teams` | 列出 / 创建自定义团队 |
| PUT / DELETE | `/api/teams/{id}` | 编辑 / 删除团队，采用相同的 `expected_version` / `?version=N` 冲突检查 |
| GET / POST | `/api/extensions/mcp` | 列出 / 添加 MCP 配置；返回的环境变量与请求头值为 `***` |
| PUT / DELETE | `/api/extensions/mcp/{id}` | 编辑 / 删除 MCP 配置，检查版本 |
| POST | `/api/extensions/mcp/{id}/test` | 初始化并发现工具，返回 `{tools, truncated, protocol}`，最多 100 个工具；允许测试未启用服务 |
| GET / POST | `/api/extensions/plugins` | 列出 / 导入若境 JSON 技能包 |
| PATCH | `/api/extensions/plugins/{id}` | `{enabled, expected_version}` 启停插件及其技能 |
| DELETE | `/api/extensions/plugins/{id}?version=N` | 卸载插件；已复制的自定义技能与历史任务不受影响 |

`TeamInput`：`{name, description, engine, instructions, members: [{role, instructions}], skill_ids: string[], enabled, expected_version?}`。角色不可重复，只允许适用于所选引擎的成员，必须包含 `producer`、`qa` 及对应工程师。绑定 Skill 必须存在且与引擎及成员兼容。

`MCPInput`：`{name, description, enabled: false, transport: "http"|"stdio", url, command, args: string[], env: Record<string,string>, headers: Record<string,string>, roles: string[], expected_version?}`。`roles` 为空表示所有专家。保存不连接服务；鉴权值 `***` 仅在目标未变且已有该配置项时保留原值，清空字典移除鉴权。HTTP 使用 Streamable HTTP，stdio 直接运行可执行程序；每次操作独立连接，超时 60 秒。工具执行时再次检查启用状态与专家范围。

插件清单：`{name, description, version: string, skills: SkillFields[]}`；最多 30 个插件，每包 1–20 个 Skill。未知字段拒绝，安装后的技能携带 `plugin_id` / `plugin_name`，`builtin: true` 表示只读、可复制。插件条目的 `version` 为整数编辑版本，清单版本保存在 `manifest_version`。插件不运行任意代码。

`POST /api/projects/{pid}/runs` 新增可选 `team_id`，仅适用于 `mode: "team"`，团队必须启用且引擎匹配。团队绑定的 Skill 与显式 `skill_ids` 合并；未绑定且未显式选择时保持自动匹配。返回运行包含 `team_id` 和 `context.team` 快照，制作人与专家使用快照中的分工和指令，计划及 QA 修复不得派给团队外成员。

## 存储管理

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/storage` | 本机磁盘信息、若境数据目录占用与项目明细 |
| POST | `/api/storage/clean` | 仅清理 `RUOJING_HOME/cache` 中的普通文件，返回 `{cleaned_bytes, skipped_entries, failed_entries}` |

统计返回 `total_bytes` / `available_bytes`（数据目录所在磁盘的总容量 / 可用空间）、`used_bytes`（若境目录内文件大小之和）、`project_bytes`（项目文件与运行记录，不含 assets）、`asset_bytes`（各项目 assets 目录）、`cache_bytes`（应用 cache 目录）、`other_bytes`（设置、能力库等）；四项分类互不重叠且合计等于 `used_bytes`。按文件逻辑大小统计，不包含目录元数据。`usage_by_project: [{project_id, name, bytes}]` 包含每个项目的资源，按占用降序排列；元数据损坏或缺失时仍统计文件夹，以项目 ID 显示名称。`data_path` 为实际数据目录，`skipped_entries` 为跳过的链接或不可访问项数；统计期间文件可能变化。

清理不跟随符号链接或 Windows junction，不处理项目文件、生成资源、运行记录、设置、引擎缓存或其他位置的临时文件；不存在缓存目录时返回 0，不删除空目录。清理失败的文件保留并计入 `failed_entries`，未访问的项计入 `skipped_entries`，`cleaned_bytes` 只计入成功删除文件的逻辑大小。有专家任务运行时返回 409；磁盘信息不可读时统计接口返回 503。

## 项目

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/projects` | `Project[]`（按更新时间倒序） |
| POST | `/api/projects` | 新建 `{name, engine, dimension, description?}` → `Project` |
| GET | `/api/projects/{pid}` | `Project` |
| DELETE | `/api/projects/{pid}` | 删除 |
| GET | `/api/projects/{pid}/assets` | `Asset[]` |
| GET | `/api/projects/{pid}/files` | 游戏工程文件树 `FileNode[]`（相对 `game/`） |
| GET | `/api/projects/{pid}/file?path=` | `{path, content}`（文本文件） |
| POST | `/api/projects/{pid}/images` | 直接生图 `{prompt, purpose?, size?, provider?}` → `Asset` |
| POST | `/api/projects/{pid}/models` | 直接建模 `{mode:"parametric"|"text"|"image", prompt, image_asset_id?, provider?}` → `Asset` |
| POST | `/api/projects/{pid}/build` | `{action:"validate"|"run"|"export", target?}` → `BuildResult` |

```ts
type Project = { id: string; name: string; engine: string; dimension: "2d"|"3d"; description: string;
                 created_at: string; updated_at: string; preview_url: string|null };
type Asset = { id: string; kind: "image"|"model"|"audio"|"file"; name: string; path: string; url: string;
               preview_url: string|null; source: string; prompt: string; meta: Record<string, any>; created_at: string };
type FileNode = { path: string; name: string; type: "file"|"dir"; size?: number; children?: FileNode[] };
type BuildResult = { ok: boolean; action: string; log: string; artifacts: string[]; url?: string|null };
```

`url` / `preview_url` 是可直接访问的静态地址（`/files/{pid}/...`），对模型资产 `url` 指向 `.glb`，`preview_url` 指向渲染图（可能为空）。
网页游戏预览地址：`Project.preview_url`（如 `/files/{pid}/game/index.html`）。

## 运行（专家团队）

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/projects/{pid}/runs` | `{prompt, mode:"team"|"expert", role?, skill_ids?: string[] | null}` → `Run` |
| GET | `/api/projects/{pid}/runs` | `Run[]`（不含 events） |
| GET | `/api/runs/{rid}` | `Run`，含最近 500 条 `events` |
| POST | `/api/runs/{rid}/cancel` | 取消 |

```ts
type Task = { id: string; role: string; title: string; instructions: string; depends_on: string[];
              status: "pending"|"running"|"completed"|"incomplete"|"failed"|"cancelled"|"skipped";
              required_artifacts?: string[]; termination_reason?: string; steps?: number;
              tool_errors?: {call_id: string; tool: string; error: string}[];
              result: string; error: string; artifacts: string[]; started_at: string|null; finished_at: string|null };
type Run = { id: string; project_id: string; prompt: string; mode: "team"|"expert"; role: string|null;
             skill_ids: string[]|null;
             status: "queued"|"planning"|"running"|"completed"|"incomplete"|"failed"|"cancelled";
             final_qa_id?: string;
             plan_summary: string; tasks: Task[]; summary: string; error: string;
             created_at: string; finished_at: string|null; usage: {prompt_tokens: number; completion_tokens: number};
             events?: Event[] };
```

`skill_ids` 省略或为 `null` 时沿用自动匹配；`[]` 表示本次不使用 Skill；非空列表仅使用所选技能，按顺序去重，最多 106 项。已删除、停用、引擎不兼容或不适用于本次专家的选择返回 400。任务保存选择及技能内容版本快照，后续修改不影响已创建的任务。

## WebSocket 事件

`incomplete` 是终态：表示步数耗尽、缺少必要产出、未提交 QA 或最终验收未通过；已有产出保留。
`failed` 表示至少一个任务发生执行错误。团队只有全部任务执行成功、必要文件存在、最终 QA 通过当前工程版本的校验和运行检查才会 `completed`。
同一项目的多次运行按队列执行，不同项目及同一次运行中无依赖的任务可以并发。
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
| `task.status` | `{status, result?, error?}` |
| `agent.delta` | `{text}` 模型流式文本增量 |
| `agent.message` | `{text}` 一步结束时的完整助手消息 |
| `tool.started` | `{call_id, tool, arguments}` |
| `tool.completed` | `{call_id, tool, ok, output}`（output 为截断后的字符串） |
| `asset.created` | `{asset: Asset}` |
| `log` | `{level, message}` |

客户端可发送 `{"type":"ping"}`，服务器回 `{"type":"pong"}`。
