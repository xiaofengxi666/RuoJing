# 雨滴织谱 · Rain Score

读出玻璃窗上的雨谱，再用三种音高复现三段逐渐加长的乐句。

## 操作

点击开始回奏，用三个音高按钮作答。空格切换到回奏，1、2、3 输入音高。

Tap Echo, then use the three note buttons. Space starts an echo, and 1–3 play the notes.

## 改造

motifs 定义每段音符顺序。声音由 Web Audio 生成，音名和位置用于读谱。
规则与画面入口在 `src/main.js`。公共界面位于 `vendor/ruojing-starters/`，从同一 HTTP 目录加载。
