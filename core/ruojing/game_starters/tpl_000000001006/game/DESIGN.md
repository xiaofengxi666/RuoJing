# 盐丘推箱 · Salt Yard

在海盐仓中把两只木箱推到标记货位，给工人留出回身的空间。

## 操作

方向键或屏上方向按钮移动与推箱，R 或重置按钮可重来。

Use the arrows to move and push. Press R or tap Reset to restore the yard.

## 改造

yard 是四周封闭的双箱 ASCII 小地图。箱子只能推，不能拉。默认每次推箱后检查是否还能把两只箱子都送到货位；贴墙但仍可送达时不会判负。关闭 strict_corners 可取消死局判负。体力单独结算。
改成大关卡时，每次最多搜索 4096 个推箱状态；超出时保留操作，不将未搜索完的局面判为死局。
规则与画面入口在 `src/main.js`。公共界面位于 `vendor/ruojing-starters/`，从同一 HTTP 目录加载。
