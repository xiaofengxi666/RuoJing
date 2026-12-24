# 若境游戏自动试玩与验收

让智能体在本机若境项目里操作游戏，查看实际截图，对照同一版工程核验规则和交付结果。支持 Web 项目和 DSL 导出的网页版本。手机模式使用浏览器模拟触控。规则回放需要游戏提供兼容的规则接口。

## 首次连接

1. 使用 Python 3.11 或更高版本。请确保启动 JiuwenSwarm 的环境中，`python` 指向安装了依赖的解释器。在解压后含 `server.py` 的目录运行 `python -m pip install -r requirements.txt`。已安装匹配版本的 `ruojing-core[mcp]` 时可以直接运行 `python -I -c "import mcp, httpx"` 检查。
2. 在同一台电脑上启动[若境 Core](https://atomgit.com/xiaofengxi/RuoJing)。先在启动环境里设置本次专用的 `RUOJING_AUTH_TOKEN`，使用至少 32 个可见 ASCII 字符的随机值。准备好 Web 项目或 DSL 网页产物，安装 Edge 或 Chrome。验收还需要配置若境模型，Web 工程校验需要 Node.js。
3. 在 JiuwenSwarm 中连接「若境游戏自动试玩与验收」，填写本机 Core 地址（如 `http://127.0.0.1:8765`）和同一次启动的创作令牌。令牌拥有若境创作权限，仅在受信任的本机凭据表单中填写。不要发到聊天、提交到代码库或填入市场发布页。重启 Core 并更换令牌后请更新连接。
4. 从若境项目中取得 `prj_` 开头的项目编号。也可在有同一启动环境的终端，进入若境源码的 `core` 目录执行 `python -m ruojing.cli workspaces` 查看编号。预览链接和试玩证据仅供获授权的项目成员使用。

使用其他 stdio 客户端时，将 `command` 设为已安装依赖的 Python 绝对路径，把最后一个参数 `server.py` 换成解压后脚本的绝对路径。通过客户端的环境变量配置传入上面两个字段。建议将试玩调用超时设为 210 秒，为 Core 的 180 秒请求留出余量。

## 先看首屏

把下面的项目编号换成自己的编号，发送这句话。

> 请用 game_delivery 记录项目 prj_example 的版本，再用 game_use 在桌面和手机各观察一次首屏，分别用 game_frame 取图。列出看见的操作入口与尚未验证的玩法。暂不启动智能体验收。

`game_use` 可用以下参数。每次调用从新浏览器页面开始，连续操作放在同一份 `steps` 中。需要手机触控时把设备改为 `mobile`，点击动作使用 `touch`。

```json
{
  "project_id": "prj_example",
  "scenario": {
    "name": "检查首屏",
    "device": "desktop",
    "steps": [{"action": "inspect", "label": "记录初始界面", "capture": true}]
  }
}
```

## 七个工具

| 工具 | 输入和结果 |
| --- | --- |
| `game_preview` | 传入项目编号，取得本机可打开的预览地址。 |
| `game_use` | 提交桌面或手机输入序列，每次最多 40 步。返回试玩编号、工程版本、断言和最后观测。 |
| `game_frame` | 将试玩返回的 `id` 填入 `evidence_id`，同一项目中从第 0 帧开始取 PNG。 |
| `game_check_rules` | 给定种子、动作序列和目标状态，复测 Web 项目的 `src/rules.js` 或兼容接口，核对可重复性。 |
| `game_delivery` | 查看当前版本、验收范围、未通过的原因和交付判定。 |
| `verify_game` | 为指定版本启动体验官与 QA 验收。需要模型，会产生用量，执行前确认目标、设备、检查项与预算。 |
| `get_run` | 用验收任务的 `id` 查询状态、任务进度和模型用量，不返回完整对话和运行事件。 |

`game_frame` 按 MCP 标准返回 PNG 图片块。若客户端只显示 `[image content: ...]`，说明它用文字占位，智能体此时不能判断画面。直接接入 openJiuwen agent-core 时，给此服务设置 `McpServerConfig(include_image_content=True, ...)` 并使用支持图片的模型。请确认可以向所选模型提供游戏画面。

## 如何判断通过

先读 `game_delivery.current_revision`。经用户确认后将该值填入 `verification.expected_revision`，同时提供唯一 `request_id` 和 `acceptance` 对象。下例使用两关解谜的验收条件，请替换目标、操作、设备、项目编号和版本。可用 `max_run_tokens` 限制本次模型用量。

```json
{
  "project_id": "prj_example",
  "verification": {
    "request_id": "two-doors-qa-01",
    "expected_revision": "<替换为 current_revision 的 64 位值>",
    "acceptance": {
      "goal": "两关解谜实际通关",
      "scope": "game",
      "web_coverage": {"devices": ["desktop", "mobile"], "areas": ["progress", "ending"]},
      "criteria": [{
        "id": "puzzle", "description": "实际解开两关", "method": "playtest",
        "procedure": "先选左门进入第二关，再选右门通关。"
      }]
    }
  }
}
```

请求超时后，原样重试同一请求编号可避免重复启动。版本冲突时重新获取版本，核对新内容后使用新编号。如果状态为 `interrupted` 或 `awaiting_approval`，请在若境查看原因并处理。

用 `get_run` 轮询到结束或需要人工处理，再读 `game_delivery`。只有 `accepted` 为真、`run_id` 与本次任务一致、`current_revision` 与送验版本一致，才能报告约定范围通过。首屏截图、规则通过或任务结束都不能单独证明整款游戏已通过验收。

## 常见问题

- 启动时报找不到模块，请检查客户端实际使用的 Python 环境。若客户端没有设置工作目录，改用脚本绝对路径。
- 连接失败时检查 Core 是否在本机监听。遇到 401 或 403 时更新创作令牌。浏览器配对码和模型 API 密钥均不可用于此处。
- 没有可试玩页面时先补齐 Web 入口或重新导出 DSL 网页产物。断言要引用游戏真实提供的状态字段。
- 发布包包含连接器代码和协议定义。若境 Core、浏览器、第三方 Python 库和模型服务需另备。

[若境 RuoJing](https://atomgit.com/xiaofengxi/RuoJing) · Apache-2.0
