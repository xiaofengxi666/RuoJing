# 平台接口与社交

下列 `wx` 接口适用于原生微信小游戏、Cocos Creator 与 H5 适配层；Unity / 团结引擎项目使用已安装的微信小游戏转换 SDK 对应的 C# 封装（`WX.*`）。接入前核对基础库版本与运行时能力检测（`wx.canIUse` 或 `typeof wx.xxx === 'function'`），任何取消、无填充或失败分支都必须让玩家顺畅回到原局面。[微信小游戏 API 文档](https://developers.weixin.qq.com/minigame/dev/api/)

## 广告接入与防重复发奖

### 激励视频（`wx.createRewardedVideoAd`）

1. **单实例复用与防连点。** 按后台 `adUnitId` 复用同一实例，避免重复创建导致回调叠加。玩家点击明确标明奖励的按钮后，立即加锁并将请求绑定到当前局 ID 与目标奖励；展示前暂停游戏主循环与背景音。[创建激励视频广告](https://developers.weixin.qq.com/minigame/dev/api/ad/wx.createRewardedVideoAd.html)
2. **失败重试与恢复。** `ad.show()` 拒绝时按错误码尝试一次 `ad.load().then(() => ad.show())`；仍失败（无填充、频控、断网）时立即释放按钮锁、恢复画面与音频并提示稍后再试。
3. **按关闭回调幂等发奖。** 发奖唯一依据是 `onClose(res)`：支持结束状态的客户端仅在 `res && res.isEnded === true` 时发奖；若需兼容旧基础库，按官方文档核实 `res === undefined` 的兼容分支并实测。结算前校验请求仍属于当前局且未消费，消费标记后再把奖励与领取记录写入同一笔存档更新。切换场景或销毁时用 `offClose` / `offError` 解绑旧监听。[激励视频关闭回调](https://developers.weixin.qq.com/minigame/dev/api/ad/RewardedVideoAd.onClose.html)
4. **必测场景。** 完整观看、提前关闭、无填充、弱网、快速连点、看广告期间切后台；调试模拟结果与真机广告结果分别记录。

### 插屏、Banner 与原生模板广告

- **插屏（`wx.createInterstitialAd`）**：安排在胜负结算、章节切换等自然边界，遵守平台冷启动保护与展示频控，不打断操作；加载失败静默降级。
- **Banner 与原生模板广告（`wx.createBannerAd` / `wx.createCustomAd`）**：避开底部安全区与高频操作按钮，进入核心对局或弹窗覆盖时及时 `hide()` / `destroy()`，防止误触和审核驳回。商业化策略与收入测算见 [数据与运营](metrics-and-iteration.md#选择商业化方式)。

## 社交裂变、好友排行与复访

- **合规转发分享。** 启用右上角菜单转发时调用 `wx.showShareMenu({ withShareTicket: true, menus: ['shareAppMessage', 'shareTimeline'] })` 并注册 `wx.onShareAppMessage`（必要时注册 `wx.onShareTimeline`）；主动分享使用 `wx.shareAppMessage`。微信不提供判断是否真正分享成功的强回调，**严禁**以「分享到群即可复活/领奖」等诱导分享或强制分享作为通关门槛。
- **开放数据域与好友排行。** 同玩好友关系链只能在开放数据域（`openDataContext`）读取：主域用 `wx.setUserCloudStorage` 上报托管分数，通过 `wx.getOpenDataContext().postMessage(...)` 向子域单向发消息，子域把榜单画到 `sharedCanvas` 再由主域渲染到屏幕。子域不可发网络请求、不可把好友数据回传主域；进入对局时停止频繁重绘子域画布以省性能。
- **游戏圈、订阅消息与复访。** 社区入口可用 `wx.createGameClubButton`，注意根据安全区定位并在非主界面及时隐藏/销毁；消息触达使用 `wx.requestSubscribeMessage`，必须由玩家点击触发且明确告知用途；通过 `wx.getLaunchOptionsSync()` 与 `wx.onShow(res)` 读取 `scene` 与 `query` 识别「我的小程序」、搜一搜或好友卡片等复访来源。

## 登录、隐私、存储与支付

- **登录与游客首局。** 轻度玩法允许直接进入首局并写本地存档；需要云存档、排行或支付时调用 `wx.login` 获取临时 `code` 发给业务服务端，由服务端调用 `code2Session` 换取 `openid` / `unionid` 并签发会话。`AppSecret` 与 `session_key` 严禁出现在客户端。
- **隐私保护指引。** 若使用剪贴板、相册、用户信息等受控接口，先在公众平台配置《用户隐私保护指引》，并在运行时通过 `wx.getPrivacySetting` / `wx.requirePrivacyAuthorize` 处理授权弹窗与拒绝兜底，避免提审驳回。
- **存档版本化与缓存配额。** 存档携带 `schemaVersion` 与更新时间，兼容旧版缺省字段；通过 `wx.getFileSystemManager()` 管理远程资源缓存，定期清理过期文件防止触达本地用户文件目录上限导致写入失败。
- **虚拟支付与内容安全。** 接入内购时区分 Android 虚拟支付（米大师）与 iOS 对应合规方案，发货必须以服务端校验平台订单结果为准并支持重进补单；涉及玩家昵称、聊天或 UGC 内容时必须接入内容安全检测接口。
