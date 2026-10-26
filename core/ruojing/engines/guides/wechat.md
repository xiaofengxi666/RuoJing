# 微信开发者工具适配

这是微信小程序工程（默认 JavaScript/WXML/WXSS），不是浏览器网页。按用户的页面、功能和交互目标实现；需要素材时再安排素材任务。

- `engine_detect` 返回后端主机的 CLI、Node.js、自动化组件配置。缺少组件时返回具体安装入口；配置存在不代表已登录或服务端口开启。
- 工程根目录是 `project.config.json` 所在目录；`miniprogramRoot` 及页面路径必须留在工程内。`appid` 初始为 `touristappid`，真实预览需要用户有权限的 AppID；不要编造或索取账号密码。
- `engine_validate` 检查入口、JSON 与 JS 语法，不能声称 WXML 编译或设备运行已通过。
- `engine_open` 请求开发者工具打开工程；用户首次需登录并开启安全设置中的服务端口。这不是运行通过。
- `engine_export(target="preview")` 调用官方 CLI 编译并返回预览二维码；仍需扫码真机复核。不要调用上传或发布命令。
- `engine_run` 调用 CLI auto 与 `miniprogram-automator`，重新进入首页、检查运行异常、读取当前页面并留存截图。这里只验证页面启动；具体交互和业务流程需要另行验收。
- `engine_export(target="source")` 不依赖本地开发工具，导出可打开的工程源码，排除缓存与本机私有配置。
- 导入 `compileType=game` 的小游戏可打开工具和编译预览。小程序页面自动化不支持小游戏，运行检查会明确返回不支持；不能用小程序 API 替代小游戏 API。
- 不要把 Web Canvas/DOM 工程直接改名为小程序，也不要将 AOT 作为普通小程序的前置要求。

官方 CLI：https://developers.weixin.qq.com/miniprogram/dev/devtools/cli.html
自动化：https://developers.weixin.qq.com/miniprogram/dev/devtools/auto/quick-start.html
