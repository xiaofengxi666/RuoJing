# 工程入口与迁移

## 选择与源工程相符的构建路径

- **原生 JavaScript / 轻框架。** 在快手开发者工具创建「小游戏」，沿用 `project.config.json` 与游戏目录。`game.js` 是启动入口，`game.json` 控制 `deviceOrientation`、`showStatusBar`、`networkTimeout` 和 `subpackages` 等运行选项。首次 `ks.createCanvas()` 创建唯一上屏主画布，后续 `ks.createCanvas()` 仅创建离屏画布。[快手小游戏开发文档](https://mp.kuaishou.com/docs/develop/guide/introduce.html)
- **Cocos Creator。** 读取项目编辑器版本与现有构建配置，使用对应版本的快手小游戏构建目标或官方构建插件。将本次生成的构建目录导入快手开发者工具，核对首场景、分包与资源路径。修复务必落在源工程或自定义构建模板，再重新构建复验，避免手工改产物被下次构建覆盖。
- **Unity / 团结引擎。** 先核对 `ProjectSettings/ProjectVersion.txt`、已安装的快手小游戏 Unity 转换工具/SDK 及快手开放平台后台配置。先用包含真实触控、音频和资源加载的最小场景跑通构建、预览二维码与真机启动，再接入完整业务资源；逐项排查原生插件、线程、反射和第三方 SDK 的目标端兼容性。
- **已有 H5、微信或抖音小游戏迁移。** 保留核心玩法与存档格式，先抽出一层薄平台适配（如 `platform.js`），将 `document` / DOM / 浏览器存储 / `wx.*` / `tt.*` 映射到当前引擎适配层或 `ks.*`。先跑通首局资源加载、操作、结算和重开，再接广告、录屏分享与复访入口。若源引擎缺少经验证的快手导出目标，先交付最小可运行迁移实验与兼容性结论。

## H5 / 微信 / 抖音小游戏迁快手核心对照

| 能力域 | 常见源写法（H5 / 微信 / 抖音） | 快手小游戏适配要点 |
| --- | --- | --- |
| 全局对象与画布 | `window` / `wx.createCanvas` / `tt.createCanvas` | 无 DOM 与 CSS；首次 `ks.createCanvas()` 为唯一上屏主画布，文本与 UI 经由 Canvas 或引擎渲染，逻辑坐标与 `pixelRatio` 统一换算。 |
| 安全区与胶囊避让 | 仅按视口宽高排版 | 读取 `ks.getSystemInfoSync().safeArea` 与 `ks.getMenuButtonBoundingClientRect()`，顶部 HUD 和可点击按钮避开状态栏、刘海与右上角宿主胶囊，底部留出指示条安全距离。 |
| 触摸与输入 | `pointerdown` / `wx.onTouchStart` / `tt.onTouchStart` | 使用 `ks.onTouchStart` / `onTouchMove` / `onTouchEnd` / `onTouchCancel`；在 `onHide` 和 `onTouchCancel` 时释放按住状态，防止摇杆或移动键卡死。 |
| 音频管理 | `Audio` / `wx.createInnerAudioContext` | 使用 `ks.createInnerAudioContext()`；短音效池化复用、不用时 `destroy()` 防止实例泄漏；监听 `onHide` / `onShow` 及音频打断事件统一暂停与恢复。 |
| 本地存储与文件 | `localStorage` / `wx.setStorageSync` | 使用 `ks.getStorageSync` / `ks.setStorageSync` 或异步接口；大存档做节流与 `try/catch` 兜底防止配额满或 JSON 损坏，缓存文件通过 `ks.getFileSystemManager()` 管理。 |
| 网络与动态脚本 | `fetch` / `XMLHttpRequest` / `eval` | 使用 `ks.request`、`ks.downloadFile`、`ks.connectSocket`，全部走后台已配置合法域名的 HTTPS/WSS；禁止 `eval`、`new Function` 与远程下发可执行 JS。 |
| 生命周期与登录 | `visibilitychange` / `wx.login` / `tt.login` | 用 `ks.onShow` / `ks.onHide` 驱动暂停恢复；登录走 `ks.login` + 服务端 `code2Session`，不能直接沿用微信或抖音账号体系。 |

## 主包瘦身、分包与资源加载

1. **首局优先留在主包。** 主包只放启动脚本、首屏加载画面和第一局必需的轻量资源；后续关卡、大型图集、长背景音乐与非首局界面拆入分包或远程 CDN，具体主包与总包上限以当期快手开放平台与引擎方案限额为准。
2. **分包按需加载并可重试。** 在 `game.json` 中声明 `subpackages`，进入目标场景前调用 `ks.loadSubpackage` 并在成功回调后再切换场景；弱网或加载失败时提示玩家重试，避免黑屏或卡在进度条。
3. **资产格式与路径规范。** 提前压缩纹理与音频码率、裁剪未用引擎模块和调试日志；所有资源路径严格区分大小写（Windows 模拟器不敏感，真机和打包环境会直接 404）。

## 主循环、坐标系与生命周期约定

- **原生最小工程**：可直接使用本 Skill 随附的 `assets/project.config.json`、`assets/game.json` 与 `assets/game.js` 验证画布分辨率、安全区避让和单指命中。
- **连续运动主循环**：带 `requestAnimationFrame` 的游戏，必须在 `ks.onHide` 中取消或挂起循环、暂停音频并清空持续输入；在 `ks.onShow` 恢复时重置上一帧时间戳，并对每帧 `dt` 做上限钳制（如 `Math.min(dt, 0.05)`），防止切后台或看广告返回后角色瞬移、倒计时跳变或重复启动多条循环。
- **重开清理**：每局重开统一清理定时器、临时特效节点、待结算请求标记和本局事件监听，确保第二局与首局状态完全一致。
