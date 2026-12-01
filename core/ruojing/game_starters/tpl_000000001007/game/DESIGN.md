# 灯阵校准 · Lights Out Bench

每次点按会反转当前灯和它的相邻灯，熄灭两套面板。

## 操作

点击或触摸灯位切换，全部熄灭后再进入下一面板。

Click or tap the lamps. Advance after every lamp on the panel is off.

## 改造

panels 由可达的按键集合产生初态，位掩码描述相邻关系。
规则与画面入口在 `src/main.js`。公共界面位于 `vendor/ruojing-starters/`，从同一 HTTP 目录加载。
