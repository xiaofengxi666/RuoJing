# openJiuwen 生态使用说明与组件评估

## 2026-11-03：远端市场客户端

在早期 ZIP 格式对接基础上，新增 Agentic Hub HTTP 客户端，支持市场连接、浏览器登录/用户令牌、搜索、详情、原包下载、普通 Skill 安装更新和发布、本人资产审核状态与版本删除。上游市场服务仍独立部署，若境不安装其服务器、数据库或 CLI。其他资产的运行协议尚未适配为若境扩展。

实现与使用范围见 [在线技能市场](skill-market.md)。官方公开列表已完成只读接口验证；登录、安装、更新和发布的自动化验证使用隔离合成市场，真实账号授权与实际发布审核尚未联调。

以下保留 2026-10-23 的早期组件评估与 ZIP 格式验证记录；其中“不新增运行依赖”“未接入市场”的描述对应当时实现。当前客户端显式依赖 PyYAML，保留原有离线 ZIP 导出接口。

## 早期组件评估

基于 2026-10-23 用户提供的 `skillhub-develop`、`agent-memory-mem2.0`、`deepsearch-dev` 本地源码评估。

## 已使用：jiuwenswarm 的完成判定设计

此前开发还参考了用户提供的 `jiuwenswarm`。这应列入 openJiuwen 生态使用说明，使用方式是设计参考与独立实现。具体包括：

| 上游位置 | 若境采用的设计 |
| --- | --- |
| `jiuwenswarm/runtime/iteration_limit.py` | 迭代上限是独立终止原因，不能当作成功 |
| `jiuwenswarm/common/cron_team_completion.py` | 区分单个任务结束与整个团队满足完成条件 |
| `jiuwenswarm/extensions/video_duplex/backend/tasks/service.py` | 仅成功完成的依赖才能放行下游任务 |

若境继续使用自己的 Python 执行循环、任务图和验收机制，没有安装 jiuwenswarm SDK 或复制其实现。已有来源记录见根目录 `NOTICE` 和 [专家团执行与验收](expert-runtime.md)。本次核对的上游分发名为 `workswarm`，版本 `0.2.5.beta1`，本地 HEAD 为 `bb8535704775a1205c86ce15e16505f4ae05954f`；这是当前核对快照，不将它追认为最初参考时的提交。

## 实际接入：skillhub 普通 Skill 包格式

若境已有本地技能广场、JSON 插件和技能版本，缺少标准的对外分发产物。本轮接入 Agentic Hub 的普通 Skill ZIP 格式，不安装 skillhub 后端或 CLI 到桌面运行环境。

在「我的 Skill」或「设置 → Skill 技能」打开自定义技能，展开「导出 Agentic Hub 技能包」，填写发布标识、作者署名和三段数字版本，点击「下载 Skill ZIP」。导出使用编辑器当前内容，也支持尚未保存的草稿；不会保存或改写技能。

ZIP 包含 `<发布标识>/SKILL.md` 和同目录的 `README.md`。发布标识与 `SKILL.md` 的 `name` 一致；中文名称使用上游读取的 `display_name`，作者与版本独立填写。若境的专家和引擎范围存为自定义 metadata，不转成其他平台的权限、自动启用或常驻配置。导出不自动指定内容许可证，作者须为自己有权分发的内容补充许可证及必要的来源声明。

当前仅支持普通指令型 Skill，不导出专家团、MCP 连接器、插件代码、参考文件或项目资产。内置/第三方技能不提供此包导出入口；复制成自定义技能后仍需自行补齐所引用的文件和许可。其他 Agent 是否能执行这些指令，取决于接收平台的工具与项目环境。

导出是本地操作，不上传数据，不调用模型，不配置发布凭据。可以通过「打开 Agentic Hub」访问官方市场。使用上游 CLI 时，先解压 ZIP，再对技能目录执行 `agentichub validate`；配置市场地址和令牌后，以 `agentichub publish <目录> --plugin-version 1.0.0` 发布。托管市场的账号、审核与发布闭环尚未联调。当前本地 CLI 文档注明尚未发布 PyPI，按其源码安装说明使用。

后端接口：`POST /api/skills/skillhub-export`，使用现有创作端鉴权。请求字段为 `skill`（现有 SkillInput）、`slug`、`author`、`version`。返回 ZIP，仅从这些明确提交的字段生成文件，不读取项目、设置或来源目录。ZIP 路径使用严格标识校验，拒绝目录穿越、控制字符及 Windows 保留名；文件元数据固定，相同内容可重复生成一致的 ZIP。

## 暂不接入：agent-memory

核对了 `pyproject.toml`、`examples/config.yml` 和 `jiuwen_memory/config/defaults.py`。其默认离线装配使用内存存储、hashing embedder 和 echo LLM；这些不等同于真实语义模型，也不能仅靠安装就改善现有检索。若境已有 BM25、带来源的项目记忆、人工修订、回滚与运行快照，暂未发现必须新增第二套记忆存储的缺口。

后续若真实任务暴露关键词召回不足，可评估真实 embedding/重排后端，并验证项目隔离、冻结版本、延迟与成本，再接到可重建的检索索引层。无需因此替换 `project_memory.py`。本轮未复制其代码、安装依赖或修改项目记忆行为。

## 暂不接入：deepsearch / codesearch

核对了 `deepsearch/pyproject.toml`、`codesearch/pyproject.toml`、`base/pyproject.toml`。DeepSearch 支持本地知识检索，不是只能搜索公网；但其 SDK 直接依赖另一套 `openjiuwen[observability]` 及文档、绘图等组件。当前 CodeSearch 的基础依赖也声明了 `openjiuwen-search-base[workflow,milvus,embed]`，虽然存在可选无 Milvus 的 retropus 路径，直接安装仍会带入相关依赖。

本地源码已有 JS/TS 等 CodeGraph 扩展，不能仅凭旧简介把能力限定为 Python。若境当前已有工程搜索和知识引用机制，尚未证明需要额外运行一个多轮检索 Agent。后续在大型游戏工程定位或跨资料综合分析任务上比较收益，再考虑独立服务接入。本轮未复制其代码或安装依赖。

## 来源与验证

skillhub 格式依据：`cli/cli_core/plugin.py` 的 `plugin_validate`、`plugin_pack`、`_build_skill_like_plugin_yaml_for_publish`，以及 `cli/openjiuwen_agentichub/README.md`。适配器独立实现，采用 Python 标准库和若境已有的 Pydantic，不新增运行依赖。来源已记入根目录 `NOTICE` 的「设计参考（未包含其代码）」部分。

验证命令（从 `core/` 执行）：

```text
python -m pytest tests/test_skillhub.py tests/test_library.py
python scripts/verify_skillhub_export.py <skillhub源码目录>
```

第二个命令使用提供的上游真实 CLI 对导出包执行 `validate` 和 `pack`，并用上游 YAML 解析依赖检查中文、多行文本及元数据往返；不会安装依赖、发布或修改上游源码。浏览器验证检查自定义技能导出入口、ZIP 下载和手机布局。

浏览器验证：先在 `web/` 执行 `npm run build`，再从 `core/` 执行 `node scripts/verify_skillhub_export_ui.mjs [Chromium路径]`。验证使用临时数据目录，不调用模型或市场。

2026-10-23 验证结果：

- 上述后端用例共 63 项通过，覆盖原有技能行为、导出不修改存储、创作端鉴权、路径/元数据校验与文本转义。
- 本地上游 CLI 的 `validate`、`pack` 通过，YAML 解析后的中文与多行描述保持一致。验证时 `cli/cli_core/plugin.py` 的 SHA-256 为 `7d100e423a033b42ae6f1c79b7063b01ebb55ef38beb63da6d85e027ca0f6568`。
- 前端 TypeScript 检查与生产构建通过。
- 真实浏览器完成 ZIP 下载，确认技能内容、版本及启用状态未变化；390px 手机视口无横向溢出，内置技能不显示该导出入口，无页面异常。运行证据位于 `.validation/skillhub-browser-1792759739289/`（本地验证产物，不随源码发布）。
