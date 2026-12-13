# @Computer use 应用操作

在首页或项目对话的输入框开头键入 `@`，用 ↑ / ↓ 选择应用，按 Enter 或 Tab 补全，Esc 收起。也可打开「+ → @Computer use」。已有正文时，点击输入框下方的应用名称切换连接，或点 × 退出应用操作；两者都会保留正文。按 Ctrl + Enter 发送。已有任务运行时，先选「排到下一轮」。

| 示例 | 行为 |
| --- | --- |
| `@Computer use 查看当前打开的设计稿` | 在本轮可用的应用工具中自动选择。 |
| `@Computer use [Adobe Photoshop] 打开海报.psd` | 按名称指定应用，也支持 `【应用名】`。 |
| `@Computer use Blender: 制作一个桌面调音台` | 优先走 Blender 实时通道；未启用时可用匹配的 MCP。 |
| `@Computer use [mcp:服务ID] 查看图层` | 只选这个 MCP 连接。菜单会为同名服务填写实际 ID。 |
| `@Computer use -- 需求：导出当前图层` | `--` 后全部作为正文，不把冒号或方括号前后的文字解析成应用名。 |

先在「我的扩展 → MCP 服务」配置并启用应用工具，或启用内置 Blender 实时通道。输入框只读取已启用的连接清单，不自动启动服务。选定连接后可点「检测连接」：MCP 会连接服务并列出工具，Blender 只检查通道，不启动窗口。能执行哪些操作取决于实际接入的工具；这不是通用鼠标键盘遥控。

指定应用时，优先精确匹配名称或 ID，再匹配部分名称、ID 和描述。匹配多条时必须选择具体连接。提交后只允许本轮选中的 MCP 连接及版本；排队期间停用或修改指定连接，请重新选择并发送。任务不会修改项目的共享 MCP、专家或制作路线设置，也不会因为提到游戏而自动要求整款游戏试玩验收。

请选择若境 Agent、Codex CLI 或 Claude Code CLI 运行时。工具调用按本轮权限审批；只有明确确认「完全访问」后才能使用本机文件和终端工具。完全访问不会绕过同名歧义或让已失效的 `[mcp:服务ID]` 改用其他连接。运行记录区分查询工具目录和实际应用调用；没有成功调用回执时请核对应用状态，不要只凭助手的文字判断操作已完成。

Blender 是内置的专用应用通道，可在可见窗口中建模，导出 GLB 到项目资产库。启用步骤如下。

可选功能。开启后，3D 建模师可以在你正在运行的 Blender GUI 里逐步建模、截图让视觉模型对照参考图检查，再导出 glb 进入资产库。适合参数化拼块做不出来的造型，如角色曲面、发型和服装。

不需要安装 DeepSeek Harness：若境直接调用随项目分发的独立后端
`integrations/dsh-blender-plugin/runtime/server.mjs`。DeepSeek Harness 仓库只
用于理解上游 DSH 插件接口，若境不会要求把 Harness 作为运行依赖安装。

```
建模师 → 若境 core（blender_rt_*）→ HTTP 127.0.0.1:9877 → server.mjs → TCP 9876 → Blender 内的 addon
```

## 开启步骤

1. **安装 Blender 4.x / 5.x**。若境沿用「设置 → 引擎」中的 Blender 路径，也会检查 `BLENDER_EXE`、PATH 和常见安装目录。
2. **启动若境**：桌面应用会自动启动项目内置的 Blender 实时后端（端口默认为 `9877`）。
3. **一键打开并连接**：进入「我的扩展 → 内置扩展」，在「Blender 实时通道」卡片上点 **启动并连接 Blender**。若后端尚未运行或已退出，按钮先自动启动内置后端，再打开 GUI、加载内置 DSH Blender Bridge，并调用与 N 面板 **Connect** 相同的操作。无需手动运行 Node、安装 addon 或点击 Blender 面板，GUI 首次等待上限约 90 秒，后端补启动另最多等待约 12 秒。
4. **允许 AI 使用**：打开卡片的启用开关。启用后，3D 建模师也可以通过 `blender_rt_start` 自动完成第 3 步；通道默认关闭时，AI 看不到这些工具。单独点击启动按钮不会自动打开授权开关。「检测连接」仅检查当前连接。

### 从聊天打开 Blender 建模

在首页或项目对话输入 `@Computer use Blender: 制作一个桌面调音台，带四个推子和两个旋钮`。首次使用时可点击输入框提示中的「配置应用工具」，启用「Blender 实时通道」，再返回对话发送。

任务开始时，若境打开 Blender 窗口或复用已连接的窗口。3D 建模师在当前场景中制作，使用实时导出把 GLB 存入项目资产库。运行记录显示启动、建模和导出结果。工具调用按输入框选择的权限执行。

开发环境或排查问题时，可在若境项目根目录手动运行后端：
   ```bash
   node integrations/dsh-blender-plugin/start-server.mjs
   ```

已有健康连接时直接复用，不另开窗口。正在启动、连接超时或插件加载失败的窗口仍会保留，再次点击不会重复打开。现有 Blender 没有运行 Bridge 时，无法向它注入连接命令，会打开一个使用默认场景的独立窗口；若需接入已有工作场景，可在原窗口手动安装 addon 并 Connect。自动加载只作用于本次会话，不覆盖已安装 addon、不保存偏好或场景。

后端端口默认 9877。如需修改，在启动 server.mjs 和若境 core 的环境中设置同一个 `DSH_BLENDER_HTTP_PORT`。若境 core 与 Blender 必须运行在同一系统上（导出的 glb 由 Blender 直接写入若境的资产目录）。

桌面应用默认随启动管理这个后端；使用 `RUOJING_CORE_URL` 连接外部 core 时也会启动。只通过浏览器运行 core 时，「启动并连接 Blender」同样可按需拉起后端。退出若境会停止本次由若境启动的后端；已在运行的后端会直接复用，不会在退出时关闭。**Blender GUI 独立运行，退出若境不会关闭它，未保存的场景继续保留。**重新打开若境后可以复用连接。

安装包自带 Node.js，开发环境使用暂存的 Node 或系统 Node.js 20+，也可通过 `RUOJING_NODE` 指定可执行文件。排查时设置 `RUOJING_DISABLE_BLENDER_BACKEND=1` 可暂停桌面启动时的自动启动（显式点击按钮仍会按需启动）。桌面启动日志写入 `%APPDATA%\若境\logs\core.log`，按钮补启动日志写入若境数据目录的 `blender-rt/backend.log`；默认后端工作目录为 `%APPDATA%\若境\blender-rt`，可用 `DSH_BLENDER_WORKDIR` 覆盖。GUI 启动日志和结果保存在若境数据目录的 `blender-rt/gui/<启动编号>/blender.log` 和 `status.json`，报错时会显示实际路径。

桌面壳自动把随包插件路径传给 core；独立部署 core 时，可用 `RUOJING_BLENDER_PLUGIN` 指向包含 `addon/` 的插件目录。自动启动读取后端 `/doctor` 返回的实际 addon 端口，支持 `DSH_BLENDER_ADDON_PORT` 或插件配置文件中的自定义端口，仅支持本机地址。

## 建模师可用的工具

| 工具 | 作用 |
|---|---|
| `blender_rt_start` | 启动 GUI、加载内置 addon 并自动连接；复用已有连接 |
| `blender_rt_do` | 在 Blender 中执行一小段 Python（预置 bpy/math/mathutils/Vector，跨调用状态挂在 `K` 上） |
| `blender_rt_see` | 截取当前视口或临时视角（不改场景），交给视觉模型按问题检查；可附一张参考图对照 |
| `blender_rt_plan` | 插件的检查与造型操作，如 `audit_mesh`；`op="catalog"` 列出全部 |
| `blender_rt_export` | 导出当前场景或选中对象为 glb，登记为资产，之后照常 `review_model` → `import_asset` |

只有 3D 建模师会获得这些工具，且只在「扩展」中启用之后。建模师先调用 `blender_rt_start`；无法启动时报告原因，再选择参数化建模或生成式 3D，不反复打开窗口。

## 注意

- **权限**：`blender_rt_do` 执行的代码拥有你的用户权限（读写文件、联网）。只在需要时启用并运行后端，用完在「扩展」中关闭。启用状态保存在 `library.json`，不进入设置备份，导入他人的设置不会把它打开。详见 [creator-security.md](creator-security.md)。
- **单场景**：同一个 Blender 场景同一时间只服务一个建模任务，多个任务同时用会互相覆盖。
- **写租约**：后端发现其他会话持有写租约时会拒绝写操作，若境会报「写通道被其他会话占用」。

## 常见问题

| 现象 | 处理 |
|---|---|
| 无法连接实时通道后端 | 点击「启动并连接 Blender」会自动补启动；若仍失败，报错会给出缺少的文件、端口占用或后端日志位置 |
| 日志出现 `EISDIR` / `lstat 'C:'` | 旧安装版的 Windows 资源路径前缀导致 Node 启动失败；更新后会规范化路径并使用相对脚本入口 |
| Blender 未就绪：addon 没有监听 / blender-unreachable | 点击「启动并连接 Blender」 |
| 未找到 Blender | 在「设置 → 引擎」填写可执行文件路径 |
| addon 加载失败 | 查看错误中的 blender.log（如 Blender Python 缺少 requests）；修复后关闭本次启动的窗口再重试 |
| 连接等待超时 | 窗口保留，可再次点击继续检测；不要连续手动打开多个 Blender |
| main-thread-busy | Blender 正在渲染或处于模态操作，等完成或按 Esc |
| 找不到 addon / 模块名不对 | 旧版叫 `MCP for Blender`（`blender_mcp`），需重新启用 `DSH Blender Bridge`，见插件仓库 `MIGRATIONS.md` |

更多配置见项目内 `integrations/dsh-blender-plugin/docs/配置参考.md` 与
`integrations/dsh-blender-plugin/docs/操作教程.md`。桌面安装包会把同一份代码和 Node
运行时放在安装资源目录的 `dsh-blender-plugin/`、`node/` 下，应用启动时自动管理后端。
安装包中的 addon 文件位于 `dsh-blender-plugin/addon/dsh_blender_bridge.py`。
