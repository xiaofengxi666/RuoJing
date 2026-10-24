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

## 其他图片后端

若境还支持以下图片生成后端（按需配置）：

- **OpenAI Images API**：`settings.json` 中配置 `image.openai.api_key` 和 `base_url`
- **ComfyUI**：本地运行 ComfyUI 服务，配置 `image.comfyui.base_url`（默认 `http://127.0.0.1:8188`）

切换后端：在设置中修改 `image.default`（可选值：`dashscope`、`openai`、`comfyui`）
