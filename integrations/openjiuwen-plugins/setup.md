## 安装与连接

在 Agentic Hub 选择「插件」，安装到支持 Python Tool 的 JiuwenSwarm 或 openJiuwen 宿主。解压测试时选择含 `manifest.json` 的内层目录。请使用受信任的插件和宿主。工具依赖宿主的 openJiuwen、httpx 和 jsonschema 4。仅解析技能文本的客户端可以使用工作流程与示例。

第一条推荐问题使用随包数据，只需宿主运行离线工具，不调用若境 Core。与智能体对话仍遵循宿主的模型设置。

使用真实项目时，在同一台电脑上启动支持这些 API 的[若境 Core](https://atomgit.com/xiaofengxi/RuoJing)。在受信任的宿主进程启动环境中配置 `RUOJING_CORE_URL`（默认 `http://127.0.0.1:8765`）和与本次 Core 启动一致的 `RUOJING_AUTH_TOKEN`。创作令牌至少 32 个可见 ASCII 字符。宿主进程和它加载的其他代码可能读到这些变量，建议使用独立可信环境。不要将令牌放入对话、项目、安装包或发布页。浏览器配对码和模型密钥不适用于此处。

给智能体提供现有的 `prj_` 项目编号。工具返回 `ok` 与 `data` 或 `error`。HTTP 409 表示版本、证据或运行条件需要复核。收到超时或中断后先核对状态，避免重复消耗模型额度或写入。插件只访问固定的本机接口。项目记录、源码片段或技能内容可能随工具结果进入宿主模型，请在允许的环境中使用。

[Apache-2.0 许可证](LICENSE) · [署名](NOTICE)
