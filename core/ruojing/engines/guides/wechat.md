# 微信开发者工具适配

先读工程根目录的 `project.config.json`。默认小程序使用 JavaScript、WXML、WXSS。小游戏使用 `compileType=game`，从 `gameRoot`（缺省时取 `miniprogramRoot` 或根目录）内的 `game.js` 和 `game.json` 启动。

- `engine_detect` 返回后端主机的 CLI、Node.js、自动化组件配置。缺少组件时返回具体安装入口；配置存在不代表已登录或服务端口开启。
- 工程根目录是 `project.config.json` 所在目录；`miniprogramRoot` 及页面路径必须留在工程内。`appid` 初始为 `touristappid`，真实预览需要用户有权限的 AppID；不要编造或索取账号密码。
- `engine_validate` 检查入口、JSON 与 JS 语法，不能声称 WXML 编译或设备运行已通过。
- `engine_open` 请求开发者工具打开工程；用户首次需登录并开启安全设置中的服务端口。这不是运行通过。
- `engine_export(target="preview")` 调用官方 CLI 编译并返回预览二维码；仍需扫码真机复核。不要调用上传或发布命令。
- 小程序的 `engine_run` 调用 CLI auto 与 `miniprogram-automator`，重新进入首页、检查运行异常并留存截图。
- `engine_export(target="source")` 不依赖本地开发工具，导出可打开的工程源码，排除缓存与本机私有配置。
- 小游戏的工程师先检查源码，需真机验收时导出 preview。小游戏的 `engine_run` 按当前工程版本读取真机记录。收到 `DEVICE_REVIEW_REQUIRED` 且已有预览时，用 `ask_user(scope="task")` 给出本次验收步骤，请创作者在工程面板扫码、填写设备和实测结果，并回到任务回复“已登记”。恢复后再次调用 `engine_run`。`DEVICE_REVIEW_FAILED` 的日志包含实际失败步骤。QA 根据当前版本的记录报告。
- 不要把 Web Canvas/DOM 工程直接改名为小程序，也不要将 AOT 作为普通小程序的前置要求。

官方 CLI：https://developers.weixin.qq.com/miniprogram/dev/devtools/cli.html
自动化：https://developers.weixin.qq.com/miniprogram/dev/devtools/auto/quick-start.html
