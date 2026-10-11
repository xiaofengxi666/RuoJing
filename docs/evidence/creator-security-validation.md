# 创作安全验收记录

日期：2026-10-11。范围：本机创作后台的预览隔离、接口鉴权、文件与事件票据、模型密钥绑定。所有验证使用临时项目和假密钥，没有读取用户存储、发送真实密钥或调用付费模型。

## 已验证行为

- 无令牌或错误令牌不能读取设置、改服务地址、启动运行、写项目文件、下载私有文件、申请资源票据或订阅事件。健康检查仅返回最小状态。
- CORS 预检、不受信任 Origin、`Origin: null`、伪造 Host/端口、无 CORS 简单写请求和 WebSocket 均受服务端边界检查。
- 修改 LLM、OpenAI 图片、DashScope 图片的服务地址时，省略密钥或传 `***` 都不会保留旧密钥。原泄露路径中的模型列表接口在缺少新密钥时终止，不向新远程地址发出请求。
- 配对码只能用一次，成功后轮换；浏览器刷新保留标签页会话。文件票据限定准确资源、查询参数和 GET/HEAD；WebSocket 票据限定项目且只能用一次，重复查询参数也不能通过重排改变授权对象。
- 预览通过独立 loopback 来源提供，只读且限定项目；不能读取创作页面 DOM 或调用创作 API。HTML 响应的 sandbox 同样适用于独立窗口。项目文件中的 HTML 强制下载并禁止脚本执行。
- 合法游戏警告经 `postMessage` 转发到项目事件流；错误发送窗口伪造的日志消息被丢弃。游戏仍可加载 ES module、使用本地存储并开始游玩。

## 真实浏览器验收

生产构建与 Vite 开发模式分别启动独立临时后端和 Chromium，均保留浏览器自身沙箱，没有使用 `--no-sandbox`。

两种模式均通过：浏览器配对、刷新恢复、预览开始、日志桥、事件连接、跨来源图片、受限文件下载、票据换文件被拒绝，以及 1440×1000 / 390×844 视口无创作页面横向溢出。

恶意游戏分别尝试修改设置、创建运行、读取设置、简单 POST 和 WebSocket。除正常 CSP 阻断外，还在禁用 CSP 后重新加载独立游戏页，确认请求实际到达后端并返回 403；设置和运行列表保持不变。生产及开发模式均未出现创作界面 JavaScript 异常。

- [生产模式结果](creator-security-browser-result.json) · [桌面截图](creator-security-desktop.png) · [手机截图](creator-security-mobile.png)
- [Vite 模式结果](creator-security-dev-browser-result.json) · [桌面截图](creator-security-dev-desktop.png) · [手机截图](creator-security-dev-mobile.png)

可重复运行的验收脚本为 `core/scripts/verify_creator_security.mjs`。先安装前后端依赖并构建前端，再在仓库根目录执行：

```powershell
$env:RUOJING_BROWSER = '本机 Chromium、Chrome 或 Edge 可执行文件的绝对路径'
node core/scripts/verify_creator_security.mjs
node core/scripts/verify_creator_security.mjs --dev
```

可用 `RUOJING_PYTHON` 指定 Python 可执行文件。脚本只使用本机临时端口、`.validation/security-browser-*` 数据和浏览器配置，结束后关闭本次启动的进程；日志对配对码与会话令牌脱敏。

## 回归

- 后端全量回归，排除真实浏览器专项：**367 passed, 3 deselected**。
- 收尾的鉴权、预览、API 与项目流程定向回归：**43 passed**，覆盖票据查询参数、文件响应加固，以及带请求体的 POST/PUT/PATCH/DELETE 被拒绝后预览文件保持不变。修复了 Windows 拒绝小型写请求时未读取请求体导致的偶发连接重置；这些用例与全量重叠，不累加为总数。
- 既有真实浏览器自动试玩：**3 passed, 6 deselected**，覆盖正常桌面、正常触屏，以及没有脚本报错的重开失效。
- 前端：**23 项测试通过**，TypeScript 检查与 Vite 生产构建通过。
- Electron 连接策略：**2 项测试通过**，覆盖应用路径、主窗口/主 frame 身份、文件与预览页面拒绝领取凭据，以及非本机启动地址拒绝；主进程及 preload 语法检查通过。
- 后端有一条已有的 Starlette/httpx 弃用提示，不影响结果。

仓库未安装 Electron 运行依赖，本轮没有执行桌面壳的真实启动或打包验收；浏览器中的生产构建与开发模式已实测。功能范围、配对方式和部署限制见 [本机创作安全边界](../creator-security.md)。
