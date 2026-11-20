# 作品封面与宣传图验收 · 2026-11-20

在 Windows 本机 Edge 上，用隔离数据目录启动真实 Core 与生产界面（`web/dist`），以「流星闪避」示例副本走完整流程。没有调用模型，没有上传到公网。

| 检查 | 实际结果 |
| --- | --- |
| 没有画面的新项目 | 发布对话框提示拍摄首屏或先验证，默认「不使用封面」，导出内容与原来一致。 |
| 首屏拍摄 | 点「桌面」后在隔离浏览器打开当前版本，拍下「初始画面」「开场 1.5 秒后」两帧，自动选中后一帧；结果写入 `runtime/promo/`，没有生成 `runtime/playtests/`。 |
| 试玩截图导出 | 在 Edge 中点击「流星闪避」的「开始游戏」，断言游戏进入 `playing` 状态。发布接口同时列出开场和局内两帧。选择局内帧后，部署包里的 `site/cover.jpg` 与从该帧生成的 JPEG 逐字节一致。 |
| 宣传图 | 选「竖版海报」、填写介绍后生成 1080×1920 PNG，对话框内可预览，下载文件名为 `<项目>-poster.png`。 |
| Python 安装包 | 从源码分发包构建 wheel 并离线安装到临时目录。安装后的 Core 能填入模板标题，发布接口也能列出竖版海报、链接分享卡和方形配图，三种尺寸均与模板一致。 |
| 导出 | 界面下载的部署包含 1200×630 的 `site/cover.jpg`，`release.json` 有 `cover` 字段，文件清单含封面的大小与 SHA-256。 |
| 画廊 | 「导出作品画廊」中每个作品都列出同样的候选，默认选中最新首屏的后一帧。 |
| 部署站点 | 关闭 Core 后用静态服务打开解压的 `site/`：先显示压暗的封面和「▶ 开始游戏」，iframe 尚未加载；点击后加载游戏、焦点交给游戏。390×844 视口无横向溢出，触屏点击可开始。 |
| 页面错误 | 全程无页面异常和控制台错误。 |

![发布对话框中的封面候选](promo-publish-cover-desktop-20261120.png)
![宣传图预览](promo-publish-poster-desktop-20261120.png)
![画廊条目的封面选择](promo-gallery-cover-desktop-20261120.png)
![部署站点的封面](promo-site-cover-desktop-20261120.png)
![手机视口的部署站点](promo-site-cover-mobile-20261120.png)

手机竖屏截图在两种模板中的效果（「萌宠记忆翻牌」，手机首屏拍摄）：截图按原比例放大，不留黑边。

![竖屏截图的竖版海报](promo-poster-portrait-20261120.png)
![竖屏截图的分享卡](promo-share-card-portrait-20261120.png)

在仓库的 `core` 目录下复测。封面与宣传图有 8 项后端用例，界面脚本有 8 项检查。

```powershell
..\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --basetemp=E:\rjpt-promo tests\test_promo.py
node scripts/verify_promo_ui.mjs 'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'
```

本轮完整后端回归用时 20 分 29 秒，2638 项通过，6 项跳过，0 项失败。先前失败的源码下载用例已通过。跳过项涉及 Rust/WASM 集成测试、Godot 环境和 Windows 符号链接权限。前端单元测试 278 项通过。

真实浏览器覆盖两个示例的开场画面和「流星闪避」的局内画面。多份报告之间的候选排序使用构造数据验证。社交平台展示效果和宣传图审美仍待单独评估，落地页的 `og:image` 需要部署后的绝对地址。
