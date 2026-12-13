# 若境 · 从一个念头，到一个世界

`若境_分享版.mp4` 用于在线分享，`若境_RuoJing_90s.mp4` 为高码率成片，`若境_封面.jpg` 为横版封面。两个视频均为 90 秒、1920 × 1080、60 fps、H.264 / AAC 立体声，不需要外置字幕或音轨。

| 时间 | 画面 |
| --- | --- |
| 00:00–00:13 | 星灵与若境标识；拖入场景和法师参考图，输入游戏创意 |
| 00:13–00:26 | 选择 AI 专家团，在规则画布把石灯数量从三盏改成六盏 |
| 00:26–00:41 | 飞入《风吟草甸》，在特效工作台调整配色，施法点灯 |
| 00:41–00:53 | 圈出法师，输入换装要求，滑动对照修改前后 |
| 00:53–01:02 | 桌面和手机尺寸试玩，穿越草甸 |
| 01:02–01:19 | 《雾潮突围》《萌兽合成乐》《山间邮差》《风吟草甸》试玩集锦 |
| 01:19–01:30 | 下载源码、品牌口号、项目地址 |

《Meet Pillowfort》仅作剪辑节奏与动效风格参考，未使用其视频、音乐或图形。游戏画面来自若境内置项目，星灵来自 `web/public`，特效调用 `web/src/effects`。创作界面为动效演示，并非一次 AI 任务的连续录屏。镜头、输入和红色造型在录制会话内控制，不改写原游戏。手机画面来自浏览器竖屏视口。配乐与操作音效由 `src/score.py` 合成，128 BPM，共 192 拍。

## 本地再制作

在仓库根目录用 PowerShell 执行。制作环境为 Node.js 24、已安装依赖的 `web`、Edge、Windows 字体 Noto Sans SC 可变体 / Impact / Segoe UI、Python 3.12（NumPy、SciPy、Pillow）和 FFmpeg。可用 `RUOJING_BROWSER` 和 `FFMPEG` 指定可执行文件。录制和合成仅使用本地资源，不需要模型服务。

```powershell
$env:FFMPEG = 'D:\ffmpeg\bin\ffmpeg.exe'
node promo/src/takes.mjs all
python -B -X utf8 promo/src/score.py
node promo/src/render.mjs review
python -B -X utf8 promo/src/contact.py
node promo/src/render.mjs master
& $env:FFMPEG -hide_banner -i 'promo\若境_RuoJing_90s.mp4' -map 0:v:0 -map 0:a:0 -c:v libx264 -threads 16 -preset medium -crf 20 -maxrate 10M -bufsize 12M -profile:v high -level:v 4.2 -g 120 -pix_fmt yuv420p -c:a copy -movflags +faststart 'promo\若境_分享版.mp4'
```

`src/film.js` 用拍数定义切点，`src/creation.js`、`src/magic.js`、`src/showcase.js` 分别控制创作、特效与修改、游戏集锦与交付。修改文案后可直接从 `review` 开始。源帧、配乐和分镜检查图存放在 `.validation/ruojing-film/`。再次渲染会更新同名成片和封面，需要保留旧版时请先备份。
