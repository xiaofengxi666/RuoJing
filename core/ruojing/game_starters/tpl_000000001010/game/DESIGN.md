# 云台测绘 · Cloud Observatory

旋转观测仪并切换近远焦，逐一定位三座测绘碑。

## 操作

左右转向，向上切换焦距，回车测绘，也可以触摸对应控件。

Turn with Left and Right, change focus with Up, and scan with Enter, or tap the controls.

## 改造

markers 同时定义目标方位、焦距和实验场景。调整标志物时同步确认正反转向。
规则与画面入口在 `src/main.js`。公共界面位于 `vendor/ruojing-starters/`，从同一 HTTP 目录加载。
