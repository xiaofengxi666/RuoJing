# 工程入口与迁移

## 选择与源工程相符的构建路径

- **原生 JavaScript / 轻框架。** 在抖音开发者工具创建「小游戏」，沿用 `project.config.json` 与游戏目录。`game.js` 是启动入口，`game.json` 控制 `deviceOrientation`、`showStatusBar`、`networkTimeout` 和 `subPackages` 等运行选项。首次 `tt.createCanvas()` 创建唯一上屏主画布，后续 `tt.createCanvas()` 仅创建离屏画布。[抖音小游戏开发指南](https://developer.open-douyin.com/docs/resource/zh-CN/mini-game/develop/guide/dev-guide/bytedance-mini-game) · [小游戏配置](https://developer.open-douyin.com/docs/resource/zh-CN/mini-game/develop/framework/mini-game-configuration)
- **Cocos Creator。** 读取项目编辑器版本与现有构建配置（如 3.8 的「项目 → 构建发布 → 抖音小游戏」）。将本次生成的构建目录导入抖音开发者工具，核对首场景、分包与资源路径。修复务必落在源工程或自定义构建模板（`build-templates/bytedance-mini-game`），再重新构建复验，避免手工改产物被下次构建覆盖。[Cocos Creator 3.8 发布到抖音小游戏](https://docs.cocos.com/creator/3.8/manual/zh/editor/publish/publish-bytedance-mini-game.html)
- **Unity / 团结引擎。** 先核对 `ProjectSettings/ProjectVersion.txt`、已安装的抖音 Unity SDK 与应用后台登记的引擎形态（WebGL 或 Native 方案）。先用包含真实触控、音频和资源加载的最小场景跑通构建、测试二维码与真机启动，再接入完整业务资源；逐项排查原生插件、线程、反射和第三方 SDK 的目标端兼容性。[Unity 小游戏接入指南](https://developer.open-douyin.com/docs/resource/zh-CN/mini-game/develop/guide/game-engine/rd-to-SCgame/unity-game-access/install-connect/sc_access_guide) · [Unity 构建与发布](https://developer.open-douyin.com/docs/resource/zh-CN/mini-game/develop/guide/game-engine/rd-to-SCgame/unity-game-access/packaging-release/sc_publish)
- **已有 H5 或微信小游戏迁移。** 保留核心玩法与存档格式，先抽出一层薄平台适配（如 `platform.js`），将 `document` / DOM / 浏览器存储 / `wx.*` 映射到当前引擎适配层或 `tt.*`。先跑通首局资源加载、操作、结算和重开，再接广告、录屏与侧边栏。若源引擎缺少经验证的抖音导出目标，先交付最小可运行迁移实验与兼容性结论。[抖音小游戏进阶指南](https://developer.open-douyin.com/docs/resource/zh-CN/mini-game/develop/guide/dev-guide/study-guide)

## H5 / 微信小游戏迁抖音核心对照

| 能力域 | 常见源写法（H5 / 微信） | 抖音小游戏适配要点 |
| --- | --- | --- |
| 全局对象与画布 | `window` / `document.createElement('canvas')` / `wx.createCanvas` | 无 DOM 与 CSS；首次 `tt.createCanvas()` 为上屏画布，文本和 UI 需通过 Canvas 或引擎渲染，逻辑坐标与 `pixelRatio` 统一换算。 |
| 安全区与胶囊避让 | 仅按视口宽高排版 | 读取 `tt.getSystemInfoSync().safeArea` 与 `tt.getMenuButtonBoundingClientRect()`，顶部 HUD 和可点击按钮避开状态栏、刘海与右上角宿主胶囊，底部留出指示条安全距离。 |
| 触摸与输入 | `addEventListener('pointerdown')` / `wx.onTouchStart` | 使用 `tt.onTouchStart` / `onTouchMove` / `onTouchEnd` / `onTouchCancel`；在 `onHide` 和 `onTouchCancel` 时释放按住状态，防止摇杆或移动键卡死。 |
| 音频管理 | `Audio` / `WebAudio` / `wx.createInnerAudioContext` | 使用 `tt.createInnerAudioContext()`；短音效池化复用、不用时 `destroy()` 防止实例泄漏；监听 `onHide` / `onShow` 及音频打断事件统一暂停与恢复。 |
| 本地存储与文件 | `localStorage` / `wx.setStorageSync` | 使用 `tt.getStorageSync` / `tt.setStorageSync` 或异步接口；大存档做节流与 `try/catch` 兜底防止配额满或 JSON 损坏，缓存文件通过 `tt.getFileSystemManager()` 管理。 |
| 网络与动态脚本 | `fetch` / `XMLHttpRequest` / `eval` | 使用 `tt.request`、`tt.downloadFile`、`tt.connectSocket`，全部走已配置合法域名的 HTTPS/WSS；禁止 `eval`、`new Function` 与远程下发可执行 JS。 |
| 生命周期与登录 | `visibilitychange` / `wx.onShow` / `wx.login` | 用 `tt.onShow` / `tt.onHide` 驱动暂停恢复；登录走 `tt.login` + 服务端 `code2Session`，不能直接沿用微信 `openid` 体系。 |

## 主包瘦身、分包与资源加载

1. **首局优先留在主包。** 主包只放启动脚本、首屏加载画面和第一局必需的轻量资源；后续关卡、大型图集、长背景音乐与非首局界面拆入分包或远程 CDN，具体包体上限以当期应用后台与引擎方案限额为准。[代码包与分包](https://developer.open-douyin.com/docs/resource/zh-CN/mini-game/develop/guide/basic-function/subpackages/introduction)
2. **分包按需加载并可重试。** 普通小游戏在 `game.json` 中声明 `subPackages`，进入目标场景前调用 `tt.loadSubpackage` 并在成功回调后再切换场景；弱网或加载失败时提示玩家重试，避免黑屏或卡在进度条。
3. **资产格式与路径规范。** 提前压缩纹理与音频码率、裁剪未用引擎模块和调试日志；所有资源路径严格区分大小写（Windows 模拟器不敏感，真机和打包环境会直接 404）。

## 主循环、坐标系与生命周期约定

- **原生最小工程**：可直接使用本 Skill 随附的 `assets/project.config.json`、`assets/game.json` 与 `assets/game.js` 验证画布分辨率、安全区避让和单指命中。[新手教程与真机预览](https://developer.open-douyin.com/docs/resource/zh-CN/mini-game/develop/guide/dev-guide/newbie-tutorial)
- **连续运动主循环**：带 `requestAnimationFrame` 的游戏，必须在 `tt.onHide` 中取消或挂起循环、暂停音频并清空持续输入；在 `tt.onShow` 恢复时重置上一帧时间戳，并对每帧 `dt` 做上限钳制（如 `Math.min(dt, 0.05)`），防止切后台或看广告返回后角色瞬移、倒计时跳变或重复启动多条循环。
- **重开清理**：每局重开统一清理定时器、临时特效节点、待结算请求标记和本局事件监听，确保第二局与首局状态完全一致。
