# 潮汐信标

方向键或 WASD 每次前进一格。沿码头收集三枚透镜，抵达北门按 E 点亮信标。R 随时重新开始。

H 举盾。在南码头起点站定可以挡浪，在其他位置或移动中会落空。向码头外移动触发边界反馈。M 切换减少动态效果，结果始终显示在 HUD。游戏把已确认事件保存在 Player 的最近 32 条记录中，字段见 `mechanic_contract.json`。在若境「2D 特效 → 护盾受击 → 游戏反馈」选择命中或边界事件，调整挂点、音色、音量和镜头震幅，再选择本项目并点击「保存并应用到游戏」。

画布「模型换装与复验」读取工程根目录的 `ruojing-playtest.json`。巡岛员使用带蒙皮的 GLB 和 `Walking_A` 动作；透镜和门使用静态 GLB。游戏逻辑引用固定节点，替换模型后按同一条路线复验。自带灰盒模型为若境原创。内置换装候选骑士和法师来自 Kay Lousberg 的 KayKit Adventurers（CC0）。

[KayKit Adventurers](https://kaylousberg.itch.io/kaykit-adventurers)

