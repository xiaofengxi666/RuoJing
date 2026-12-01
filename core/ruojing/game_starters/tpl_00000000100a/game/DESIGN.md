# 青檐茶档 · Tea Counter

按顾客茶类与浓淡的要求出杯，连续完成四张订单。

## 操作

选择茶叶和浓淡，再点击出杯。键盘 1、2、3 选茶，T 调浓淡，F 出杯。

Choose tea and strength, then serve. Press 1–3 for tea, T for strength, and F to serve.

## 改造

queue 存储订单。已选茶叶随上次出杯清空，错误订单累计两次就提前收档。
规则与画面入口在 `src/main.js`。公共界面位于 `vendor/ruojing-starters/`，从同一 HTTP 目录加载。
