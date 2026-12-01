# 风渠守护 · Windgate

在三条风渠上调配两台风机，引开三轮方向不同的逆潮。

## 操作

点按风机开关和开闸。数字 1、2、3 切换风机，空格开闸。

Tap the fans and sluice controls. Press 1–3 to switch fans and Space to open the sluice.

## 改造

sites 定义风机覆盖，waves 指定三渠来潮，保持各波存在可防守配置。
规则与画面入口在 `src/main.js`。公共界面位于 `vendor/ruojing-starters/`，从同一 HTTP 目录加载。
