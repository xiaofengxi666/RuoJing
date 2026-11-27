# 图片生成配置指南

## 问题现象

游戏制作中，原画师调用 `generate_image` 时报错：

```
图片后端 通义万相（阿里云百炼） 尚未配置（设置 → 图片生成）
```

## 根本原因

`storage/settings.json` 中 `image.dashscope.api_key` 为空，若境无法调用通义万相（DashScope）的图片生成 API。

## 解决方案

### 方案 A：配置 DashScope API Key（推荐）

1. 获取 DashScope API Key：
   - 访问 https://dashscope.console.aliyun.com/
   - 登录阿里云账号
   - 进入「API-KEY 管理」，创建或复制现有 Key

2. 在若境中配置：
   - 打开若境界面
   - 进入「设置 → 图片生成 → 通义万相（DashScope）」
   - 填入 API Key
   - 保存设置

3. 验证：重新运行游戏制作任务，原画师应该能成功生成图片

### 方案 B：使用 CSS/SVG 兜底方案（无需 API Key）

如果暂时无法配置 API Key，可以让游戏使用纯代码实现的 UI：

1. 在 GDD 中明确说明："UI 全部用 CSS + 内联 SVG + Unicode 实现，不使用位图贴图"
2. 制作人在规划时，不安排原画师的 UI 贴图任务
3. Web 工程师用 CSS 变量 + `border-image`（退化到渐变+描边）+ SVG 图标实现界面

## 相关文件

- 配置存储：`storage/settings.json`
- 图片生成器实现：`core/ruojing/providers/image/__init__.py`
- 工具入口：`core/ruojing/tools/builtin.py::generate_image`
- 服务层：`core/ruojing/services.py::generate_image`
- 透明精灵整理：`core/ruojing/tools/sprite_prep.py::prepare_sprite`（见下节）

## 生成图默认不透明

通义万相、OpenAI 与 ComfyUI 的接口都按普通图片返回。`purpose=sprite / icon / ui` 只在提示词中要求“纯色背景、居中”，返回的 PNG 通常没有透明通道，直接放进游戏会带一块背景色。原画师在导入前调用 `prepare_sprite` 去底，再用 `import_asset` 导入它返回的新资产。工具在本机处理，不消耗图片额度；原图保留在资产库中。

报告中的 `edge_contact` 不为空，说明主体贴到画布边缘、可能被裁掉，需要重新生成完整轮廓。提示“画布边框不是纯色背景”时，不要强行去底：背景图、平铺贴图和整屏插画本来就不需要透明。

## 其他图片后端

若境还支持以下图片生成后端（按需配置）：

- **OpenAI Images API**：`settings.json` 中配置 `image.openai.api_key` 和 `base_url`
- **ComfyUI**：本地运行 ComfyUI 服务，配置 `image.comfyui.base_url`（默认 `http://127.0.0.1:8188`）
- **可灵 AI** 使用 Kling Image 4.0。进入「设置 → 图片生成 → 可灵 AI」，填写可灵控制台签发的 API Key，选择可灵作为默认图片服务并保存。北京节点为 `https://api-beijing.klingai.com`，新加坡节点为 `https://api-singapore.klingai.com`。[官方鉴权说明](https://kling.ai/document-api/api/get-started/authentication)

默认图片服务 `image.default` 可选 `dashscope`、`openai`、`comfyui` 或 `kling`。
